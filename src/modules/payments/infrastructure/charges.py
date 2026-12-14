"""Reserve → network → finalize. Each database phase follows Tenant-first."""

from datetime import timedelta
from hashlib import sha256
from uuid import uuid4

from django.db import connection, transaction
from django.utils import timezone

from modules.agreements.infrastructure.django.models import Agreement, Installment
from modules.agreements.infrastructure.repository import DjangoAgreementRepository
from modules.audit.domain.enums import AuditActorKind
from modules.audit.infrastructure.correlation import correlation_id
from modules.audit.infrastructure.service import record
from modules.consumer_access.infrastructure.debt_reader import DjangoConsumerDebtReader
from modules.consumer_access.infrastructure.store import consumer_event
from modules.debts.infrastructure.django.models import Debt
from modules.negotiation.infrastructure.django.models import NegotiationSession
from modules.payments.application.ports import PaymentGateway
from modules.payments.domain.contracts import (
    ChargeQuery,
    ChargeStatus,
    CreateChargeCommand,
    GatewayError,
    GatewayFailure,
    PaymentError,
)
from modules.payments.domain.contracts import PaymentCharge as ChargeAggregate
from modules.payments.infrastructure.configuration import configuration
from modules.payments.infrastructure.django.models import (
    FinancialConfiguration,
    InstallmentPaymentState,
    PaymentCharge,
    PaymentCommand,
    PaymentEvent,
    PaymentOutbox,
    PaymentReconciliation,
    PaymentWebhookEvent,
)
from modules.payments.infrastructure.gateways import UnavailablePaymentGateway
from modules.shared.domain.currency import Currency
from modules.shared.domain.money import Money
from modules.tenancy.infrastructure.django.models import Creditor, Tenant


def autocommit():
    if connection.in_atomic_block or not connection.get_autocommit():
        raise PaymentError("payment_requires_autocommit")


def advance(row, target, now):
    entity = ChargeAggregate(
        row.id,
        row.tenant_id,
        row.customer_id,
        row.creditor_id,
        row.debt_id,
        row.agreement_id,
        row.installment_id,
        row.configuration_id,
        Money(row.amount, Currency.BRL),
        ChargeStatus(row.status),
        row.version,
        row.created_at,
        row.updated_at,
    )
    updated = entity.advance(target, row.version, now)
    row.status, row.version, row.updated_at = updated.status, updated.version, updated.updated_at


def audit(action, tenant_id, resource_id):
    record(
        action,
        tenant_id=tenant_id,
        resource_id=resource_id,
        actor_kind=AuditActorKind.SYSTEM,
        mandatory=True,
    )


def emit(tenant_id, aggregate_id, kind, reference_id, version=1, rule=None):
    now = timezone.now()
    event = PaymentEvent.objects.create(
        tenant_id=tenant_id,
        aggregate_id=aggregate_id,
        event_type=kind,
        reference_id=reference_id,
        rule_version=rule,
        occurred_at=now,
        correlation_id=correlation_id(),
    )
    PaymentOutbox.objects.create(
        tenant_id=tenant_id,
        event_id=event.id,
        aggregate_id=aggregate_id,
        aggregate_version=version,
        event_type=kind,
        occurred_at=now,
        correlation_id=event.correlation_id,
        payload={"reference_id": str(reference_id)},
    )
    return event


def locked_agreement(tenant_id, agreement_id):
    preliminary = Agreement.objects.get(id=agreement_id, tenant_id=tenant_id)
    Debt.objects.select_for_update().get(id=preliminary.debt_id, tenant_id=tenant_id)
    NegotiationSession.objects.select_for_update().get(id=preliminary.session_id)
    return Agreement.objects.select_for_update().get(id=agreement_id, tenant_id=tenant_id)


def initialize(agreement):
    # Deterministic derivation from immutable obligations under Tenant-first.
    # Existing projections are never repaired or interpreted as absent payment.
    rows = list(
        Installment.objects.filter(
            tenant_id=agreement.tenant_id, agreement_id=agreement.id
        ).order_by("sequence")
    )
    if (
        not rows
        or sum(Money(r.amount, Currency.BRL).cents for r in rows)
        != Money(agreement.payable_total, Currency.BRL).cents
    ):
        raise PaymentError("payment_projection_unavailable")
    existing = set(
        InstallmentPaymentState.objects.filter(
            tenant_id=agreement.tenant_id, agreement_id=agreement.id
        ).values_list("installment_id", flat=True)
    )
    if existing - {row.id for row in rows}:
        raise PaymentError("payment_projection_unavailable")
    InstallmentPaymentState.objects.bulk_create(
        [
            InstallmentPaymentState(
                installment_id=row.id,
                tenant_id=row.tenant_id,
                agreement_id=row.agreement_id,
                due_date=row.due_date,
                updated_at=timezone.now(),
            )
            for row in rows
            if row.id not in existing
        ]
    )
    return rows


def eligible(agreement, installment):
    if agreement.status not in {"PENDING_PAYMENT", "ACTIVE", "OVERDUE"}:
        raise PaymentError("agreement_terminal", 409)
    state = InstallmentPaymentState.objects.get(
        installment_id=installment.id, tenant_id=agreement.tenant_id, agreement_id=agreement.id
    )
    if state.status == "PAID":
        raise PaymentError("installment_paid", 409)
    if (
        PaymentReconciliation.objects.filter(
            tenant_id=agreement.tenant_id,
            charge_id__in=PaymentCharge.objects.filter(
                tenant_id=agreement.tenant_id, installment_id=installment.id
            ).values("id"),
            status__in=["DIVERGENT", "PENDING"],
        ).exists()
        or PaymentWebhookEvent.objects.filter(tenant_id=agreement.tenant_id)
        .exclude(status="DONE")
        .exists()
    ):
        raise PaymentError("financial_review_required", 409)
    if not Creditor.objects.filter(
        id=agreement.creditor_id, tenant_id=agreement.tenant_id, status="ACTIVE"
    ).exists():
        raise PaymentError("receiver_unavailable")
    return state


class UnavailableChargePolicy:
    def authorize(self, agreement, installment, now):
        raise PaymentError("charge_policy_unavailable")


class DjangoCharges:
    def __init__(self, gateway: PaymentGateway | None = None, policy=None, clock=None):
        self.gateway = gateway or UnavailablePaymentGateway()
        self.policy = policy or UnavailableChargePolicy()
        self.clock = clock or timezone.now

    def reserve(self, context, agreement_id, installment_id, key):
        from uuid import UUID

        if any(type(v) is not UUID for v in (agreement_id, installment_id, key)):
            raise PaymentError("invalid_request", 400)
        with DjangoAgreementRepository().authenticated(context) as authenticated:
            scope = DjangoAgreementRepository.scope(authenticated)
            if not Agreement.objects.filter(id=agreement_id, **scope).exists():
                raise PaymentError("not_found", 404)
            agreement = locked_agreement(scope["tenant_id"], agreement_id)
            installment = Installment.objects.filter(
                id=installment_id, tenant_id=agreement.tenant_id, agreement_id=agreement.id
            ).first()
            if installment is None:
                raise PaymentError("not_found", 404)
            intent = sha256(f"CREATE:{agreement_id}:{installment_id}".encode()).hexdigest()
            prior = PaymentCommand.objects.filter(
                **scope, installment_id=installment_id, operation="CREATE", key=key
            ).first()
            if prior:
                if prior.intent != intent:
                    raise PaymentError("idempotency_conflict", 409)
                consumer_event("payment.charge.read", authenticated.principal, prior.charge_id)
                return prior.charge_id, True
            initialize(agreement)
            visible = (
                DjangoConsumerDebtReader._query(authenticated).filter(id=agreement.debt_id).first()
            )
            if visible is None:
                raise PaymentError("obligation_not_payable", 409)
            DjangoConsumerDebtReader._entity(visible)
            eligible(agreement, installment)
            now = self.clock()
            self.policy.authorize(agreement, installment, now)
            if PaymentCharge.objects.filter(
                tenant_id=agreement.tenant_id, installment_id=installment_id, blocking=True
            ).exists():
                raise PaymentError("charge_already_reserved", 409)
            row = (
                FinancialConfiguration.objects.filter(
                    tenant_id=agreement.tenant_id, creditor_id=agreement.creditor_id
                )
                .order_by("-version")
                .first()
            )
            if row is None:
                raise PaymentError("payment_configuration_unavailable")
            config = configuration(row)
            config.validate(agreement.tenant_id, agreement.creditor_id)
            charge_id = uuid4()
            charge = PaymentCharge.objects.create(
                id=charge_id,
                **scope,
                creditor_id=agreement.creditor_id,
                debt_id=agreement.debt_id,
                agreement_id=agreement.id,
                installment_id=installment.id,
                configuration_id=config.id,
                provider=config.provider,
                account=config.account,
                external_reference=str(charge_id),
                provider_key=str(charge_id),
                amount=installment.amount,
                expires_at=now + timedelta(seconds=config.expiration_seconds),
                created_at=now,
                updated_at=now,
                next_attempt_at=now,
            )
            PaymentCommand.objects.create(
                **scope,
                installment_id=installment.id,
                charge_id=charge.id,
                key=key,
                intent=intent,
                created_at=now,
            )
            consumer_event("payment.charge.reserve", authenticated.principal, charge.id)
            emit(charge.tenant_id, charge.id, "ChargeReserved", charge.id)
            return charge.id, False

    def create(self, context, agreement_id, installment_id, key):
        autocommit()
        charge_id, replayed = self.reserve(context, agreement_id, installment_id, key)
        if not replayed:
            self.recover(charge_id)
        return self.get(context, charge_id) | {"replayed": replayed}

    @staticmethod
    def command(row):
        config = configuration(FinancialConfiguration.objects.get(id=row.configuration_id))
        return CreateChargeCommand(
            row.id,
            row.external_reference,
            row.provider_key,
            config,
            Money(row.amount, Currency.BRL),
            row.expires_at,
        )

    def recover(self, charge_id):
        autocommit()
        preliminary = PaymentCharge.objects.get(id=charge_id)
        with transaction.atomic():
            tenant = Tenant.objects.select_for_update().get(id=preliminary.tenant_id)
            agreement = locked_agreement(tenant.id, preliminary.agreement_id)
            row = PaymentCharge.objects.select_for_update().get(id=charge_id, tenant_id=tenant.id)
            now = self.clock()
            if (
                row.status == "CONFIRMED"
                or row.attempts >= 8
                or row.next_attempt_at > now
                or (row.lease_until and row.lease_until > now)
            ):
                return
            if tenant.status != "ACTIVE":
                return
            attempt = uuid4()
            row.attempt_id, row.lease_until = attempt, now + timedelta(seconds=60)
            row.attempts += 1
            row.save(update_fields=["attempt_id", "lease_until", "attempts"])
            command = self.command(row)
            try:
                installment = Installment.objects.get(id=row.installment_id)
                eligible(agreement, installment)
                self.policy.authorize(agreement, installment, now)
                can_create = row.status in {"CREATING", "UNKNOWN", "PENDING"}
            except PaymentError:
                can_create = False
            audit("payment.charge.recover", tenant.id, row.id)
        # Always query first, including recovery of a crash before first send.
        error, response = None, None
        try:
            query = ChargeQuery(
                command.external_reference, command.idempotency_key, command.configuration
            )
            response = self.gateway.get_charge(query)
            if response is None:
                # Creation after authoritative absence requires the same stable key.
                if not can_create or command.expires_at <= self.clock():
                    raise GatewayError(GatewayFailure.AMBIGUOUS)
                response = self.gateway.create_charge(command)
            response.validate(command)
        except GatewayError as exc:
            error = exc.kind
        except (TimeoutError, ConnectionError):
            error = GatewayFailure.AMBIGUOUS
        except (PaymentError, ValueError, TypeError, AttributeError):
            error = GatewayFailure.INVALID_RESPONSE
        with transaction.atomic():
            Tenant.objects.select_for_update().get(id=preliminary.tenant_id)
            agreement = locked_agreement(preliminary.tenant_id, preliminary.agreement_id)
            row = PaymentCharge.objects.select_for_update().get(id=charge_id)
            if row.attempt_id != attempt or row.status == "CONFIRMED":
                return
            if error:
                target = (
                    ChargeStatus.UNKNOWN
                    if row.status in {"CREATING", "PENDING", "UNKNOWN"}
                    else ChargeStatus(row.status)
                )
            else:
                assert response is not None
                target = response.status
            advance(row, target, self.clock())
            row.failure_code = error.value if error else ""
            row.pix, row.qr = "", ""
            if response is not None and error is None:
                row.external_id = response.external_id
                row.confirmed_expires_at = response.expires_at
                installment = Installment.objects.get(id=row.installment_id)
                try:
                    eligible(agreement, installment)
                    self.policy.authorize(agreement, installment, self.clock())
                    if row.status == "PENDING" and response.expires_at > self.clock():
                        row.pix, row.qr = response.pix_copy_paste, response.qr_code
                except PaymentError:
                    row.failure_code = "INELIGIBLE_AFTER_EFFECT"
            row.lease_until = None
            row.next_attempt_at = self.clock() + timedelta(seconds=min(3600, 2**row.attempts * 30))
            row.save()
            audit("payment.charge.create", row.tenant_id, row.id)
            emit(row.tenant_id, row.id, "ChargeObserved", row.id, row.version)

    def get(self, context, charge_id):
        with DjangoAgreementRepository().authenticated(context) as authenticated:
            scope = DjangoAgreementRepository.scope(authenticated)
            row = PaymentCharge.objects.filter(id=charge_id, **scope).first()
            if row is None:
                raise PaymentError("not_found", 404)
            agreement = Agreement.objects.get(id=row.agreement_id, **scope)
            usable = (
                row.status == "PENDING"
                and row.confirmed_expires_at is not None
                and row.confirmed_expires_at > self.clock()
                and not row.failure_code
            )
            try:
                installment = Installment.objects.get(id=row.installment_id)
                eligible(agreement, installment)
                self.policy.authorize(agreement, installment, self.clock())
            except PaymentError:
                usable = False
            consumer_event("payment.charge.read", authenticated.principal, row.id)
            return {
                "id": str(row.id),
                "status": row.status,
                "amount": str(row.amount),
                "currency": row.currency,
                "expires_at": (row.confirmed_expires_at or row.expires_at).isoformat(),
                "pix_copy_paste": row.pix if usable else "",
                "qr_code": row.qr if usable else "",
            }
