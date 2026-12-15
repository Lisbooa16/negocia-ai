"""Authenticated inbox and query results converge here. No network inside transactions."""

import json
from dataclasses import asdict
from datetime import datetime, timedelta
from hashlib import sha256
from uuid import UUID, uuid4

from django.db import transaction
from django.utils import timezone

from modules.agreements.domain.lifecycle import (
    AgreementStatus,
    TransitionEvidence,
    TransitionReason,
)
from modules.agreements.infrastructure.django.models import Agreement, Installment
from modules.agreements.infrastructure.lifecycle import DjangoAgreementLifecycle
from modules.audit.infrastructure.correlation import correlation_id
from modules.payments.application.ports import PaymentTransactionReader, PaymentWebhookVerifier
from modules.payments.domain.contracts import (
    ChargeQuery,
    EventKind,
    GatewayError,
    PaymentError,
    VerifiedEvent,
)
from modules.payments.infrastructure.charges import (
    advance,
    audit,
    autocommit,
    emit,
    initialize,
    locked_agreement,
)
from modules.payments.infrastructure.configuration import configuration
from modules.payments.infrastructure.django.models import (
    FinancialConfiguration,
    InstallmentPaymentState,
    PaymentAllocation,
    PaymentCharge,
    PaymentQueryRecovery,
    PaymentReconciliation,
    PaymentTransaction,
    PaymentWebhookEvent,
    SettlementHold,
)
from modules.shared.domain.currency import Currency
from modules.shared.domain.money import Money
from modules.tenancy.infrastructure.django.models import Tenant


def encode(event):
    event.__post_init__()
    values = asdict(event)
    values["configuration_id"] = str(event.configuration_id)
    values["occurred_at"] = event.occurred_at.isoformat()
    return values


def decode(values):
    values = dict(values)
    values["configuration_id"] = UUID(values["configuration_id"])
    values["occurred_at"] = datetime.fromisoformat(values["occurred_at"])
    values["kind"] = EventKind(values["kind"])
    return VerifiedEvent(**values)


def charge_identity_error(charge, config, event):
    if (config.tenant_id, config.provider, config.account, config.creditor_id) != (
        charge.tenant_id,
        charge.provider,
        charge.account,
        charge.creditor_id,
    ):
        return "ACCOUNT_MISMATCH"
    if event.external_reference != charge.external_reference or (
        charge.external_id is not None and charge.external_id != event.external_charge_id
    ):
        return "CHARGE_IDENTITY_MISMATCH"
    return ""


class PersistedPaymentAuthority:
    """Authority derives evidence from persisted allocations and decisions, never requests."""

    def __init__(self, evidence_id, event_id=None):
        self.evidence_id = evidence_id
        self.event_id = event_id

    def authorize(self, tenant_id, agreement_id):
        if not PaymentAllocation.objects.filter(
            id=self.evidence_id, tenant_id=tenant_id, agreement_id=agreement_id
        ).exists():
            raise PaymentError("payment_evidence_unavailable")
        return self.evidence_id

    def evidence(self, tenant_id, agreement_id, expected, target, now):
        self.authorize(tenant_id, agreement_id)
        agreement = Agreement.objects.get(id=agreement_id, tenant_id=tenant_id)
        obligations = Installment.objects.filter(agreement_id=agreement_id, tenant_id=tenant_id)
        total = obligations.count()
        paid = PaymentAllocation.objects.filter(
            tenant_id=tenant_id, agreement_id=agreement_id
        ).count()
        divergent = PaymentReconciliation.objects.filter(
            tenant_id=tenant_id,
            charge_id__in=PaymentCharge.objects.filter(
                tenant_id=tenant_id, agreement_id=agreement_id
            ).values("id"),
            status="DIVERGENT",
        ).exists()
        from modules.payments.infrastructure.overdue import consolidated, policy_for

        if (
            total == 0
            or divergent
            or consolidated(agreement, now, self.event_id) is not target
            or (target is AgreementStatus.SETTLED and paid != total)
            or target
            not in {AgreementStatus.SETTLED, AgreementStatus.ACTIVE, AgreementStatus.OVERDUE}
        ):
            raise PaymentError("payment_evidence_unavailable")
        reason = {
            AgreementStatus.SETTLED: TransitionReason.FULL_SETTLEMENT_CONFIRMED,
            AgreementStatus.OVERDUE: TransitionReason.OBLIGATION_OVERDUE,
            AgreementStatus.ACTIVE: TransitionReason.REGULARIZATION_CONFIRMED
            if agreement.status == "OVERDUE"
            else TransitionReason.PAYMENT_CONFIRMED,
        }[target]
        return TransitionEvidence(
            tenant_id,
            agreement_id,
            expected,
            target,
            reason,
            self.evidence_id,
            now,
            True,
            policy_for(agreement).version if target is not AgreementStatus.SETTLED else None,
        )


class DjangoPaymentInbox:
    def __init__(self, clock=None):
        self.clock = clock or timezone.now

    def receive_webhook(self, body, headers, configuration_id, verifier: PaymentWebhookVerifier):
        autocommit()
        if type(body) is not bytes or len(body) > 65536:
            raise PaymentError("invalid_webhook_body", 400)
        config = configuration(FinancialConfiguration.objects.get(id=configuration_id))
        event = verifier.verify(body, headers, config)
        if type(event) is not VerifiedEvent or event.configuration_id != config.id:
            raise PaymentError("invalid_webhook_scope", 403)
        return self.receive(event)

    def receive(self, event: VerifiedEvent):
        """Internal trusted boundary: caller must be a provider-specific verifier or reader."""
        autocommit()
        if type(event) is not VerifiedEvent:
            raise PaymentError("invalid_payment_evidence", 400)
        normalized = encode(event)
        fingerprint = sha256(
            json.dumps(normalized, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        config = FinancialConfiguration.objects.get(id=event.configuration_id)
        # A verified account may never be overridden by payload tenant/account fields.
        if event.account != config.account:
            raise PaymentError("webhook_account_mismatch", 403)
        with transaction.atomic():
            Tenant.objects.select_for_update().get(id=config.tenant_id)
            prior = PaymentWebhookEvent.objects.filter(
                provider=config.provider,
                account=config.account,
                external_event_id=event.external_event_id,
            ).first()
            if prior:
                if prior.fingerprint != fingerprint:
                    audit("payment.webhook.conflict", config.tenant_id, prior.id)
                    emit(config.tenant_id, prior.id, "WebhookIdentityConflict", prior.id)
                    # Commit incident while leaving original evidence untouched.
                    conflict = True
                else:
                    conflict = False
                event_id = prior.id
            else:
                now = self.clock()
                row = PaymentWebhookEvent.objects.create(
                    tenant_id=config.tenant_id,
                    configuration_id=config.id,
                    provider=config.provider,
                    account=config.account,
                    external_event_id=event.external_event_id,
                    fingerprint=fingerprint,
                    normalized=normalized,
                    occurred_at=event.occurred_at,
                    received_at=now,
                    next_attempt_at=now,
                    correlation_id=correlation_id(),
                )
                event_id, conflict = row.id, False
                audit("payment.webhook.receive", config.tenant_id, event_id)
        if conflict:
            raise PaymentError("webhook_identity_conflict", 409)
        return event_id

    def process(self, event_id):
        autocommit()
        preliminary = PaymentWebhookEvent.objects.get(id=event_id)
        with transaction.atomic():
            tenant = Tenant.objects.select_for_update().get(id=preliminary.tenant_id)
            inbox = PaymentWebhookEvent.objects.get(id=event_id, tenant_id=tenant.id)
            if (
                inbox.status == "DONE"
                or inbox.attempts >= 8
                or inbox.next_attempt_at > self.clock()
            ):
                return inbox.status
            event = decode(inbox.normalized)
            config = FinancialConfiguration.objects.get(id=inbox.configuration_id)
            charge = PaymentCharge.objects.filter(
                tenant_id=tenant.id,
                provider=inbox.provider,
                account=inbox.account,
                external_reference=event.external_reference,
            ).first()
            agreement = locked_agreement(tenant.id, charge.agreement_id) if charge else None
            if agreement:
                assert charge is not None
                initialize(agreement)
                charge = PaymentCharge.objects.select_for_update().get(id=charge.id)
            inbox = PaymentWebhookEvent.objects.select_for_update().get(id=event_id)
            inbox.attempts += 1
            identity_error = charge_identity_error(charge, config, event) if charge else ""
            if identity_error and event.kind is not EventKind.CONFIRMED:
                assert charge is not None
                emit(tenant.id, charge.id, "PaymentEventIdentityRejected", inbox.id, charge.version)
                self.defer(inbox, identity_error)
                audit("payment.webhook.process", tenant.id, inbox.id)
                return inbox.status
            if event.kind not in {EventKind.CONFIRMED, EventKind.REVERSED}:
                if charge is None:
                    self.defer(inbox, "UNKNOWN_CHARGE")
                    audit("payment.webhook.process", tenant.id, inbox.id)
                    return inbox.status
                if (
                    charge
                    and charge.status in {"CREATING", "UNKNOWN", "PENDING"}
                    and event.kind in {EventKind.EXPIRED, EventKind.CANCELLED}
                ):
                    from modules.payments.domain.contracts import ChargeStatus

                    advance(charge, ChargeStatus(event.kind.value), self.clock())
                    charge.pix, charge.qr = "", ""
                    charge.save()
                self.done(inbox)
                audit("payment.webhook.process", tenant.id, inbox.id)
                return "DONE"
            fact = PaymentTransaction.objects.filter(
                provider=inbox.provider,
                account=inbox.account,
                external_transaction_id=event.external_transaction_id,
            ).first()
            if event.kind is EventKind.REVERSED:
                if fact and (
                    fact.external_reference != event.external_reference
                    or fact.external_charge_id != event.external_charge_id
                ):
                    self.defer(inbox, "TRANSACTION_IDENTITY_CONFLICT")
                    audit("payment.webhook.process", tenant.id, inbox.id)
                    return inbox.status
                # Reversal evidence remains immutable in inbox + PaymentEvent. No compensation.
                if not charge:
                    self.defer(inbox, "UNKNOWN_CHARGE")
                    audit("payment.webhook.process", tenant.id, inbox.id)
                    return inbox.status
                if charge:
                    PaymentReconciliation.objects.get_or_create(
                        tenant_id=tenant.id,
                        event_id=inbox.id,
                        transaction_id=fact.id if fact else None,
                        defaults={
                            "charge_id": charge.id,
                            "status": "DIVERGENT",
                            "reason": "REVERSED_PAYMENT",
                            "created_at": self.clock(),
                        },
                    )
                emit(tenant.id, charge.id, "PaymentReversed", inbox.id, charge.version)
                self.done(inbox)
                audit("payment.reconciliation.divergent", tenant.id, inbox.id)
                return "DONE"
            mismatch = False
            if fact:
                mismatch = (
                    fact.amount_cents,
                    fact.currency,
                    fact.external_reference,
                    fact.external_charge_id,
                    fact.confirmed_at,
                ) != (
                    event.amount_cents,
                    event.currency,
                    event.external_reference,
                    event.external_charge_id,
                    event.occurred_at,
                )
            else:
                fact = PaymentTransaction.objects.create(
                    tenant_id=tenant.id,
                    provider=config.provider,
                    account=config.account,
                    external_transaction_id=event.external_transaction_id,
                    external_charge_id=event.external_charge_id,
                    external_reference=event.external_reference,
                    amount_cents=event.amount_cents,
                    currency=event.currency,
                    confirmed_at=event.occurred_at,
                    received_at=inbox.received_at,
                    source_event_id=inbox.id,
                    evidence_reference=event.evidence_reference,
                    correlation_id=inbox.correlation_id,
                )
                emit(tenant.id, fact.id, "PaymentConfirmed", fact.id)
                audit("payment.transaction.confirm", tenant.id, fact.id)
            if not charge:
                PaymentReconciliation.objects.get_or_create(
                    event_id=inbox.id,
                    transaction_id=fact.id,
                    status="PENDING",
                    defaults={
                        "tenant_id": tenant.id,
                        "charge_id": None,
                        "reason": "UNKNOWN_CHARGE",
                        "created_at": self.clock(),
                    },
                )
                self.defer(inbox, "UNKNOWN_CHARGE")
                audit("payment.webhook.process", tenant.id, inbox.id)
                return inbox.status
            assert agreement is not None
            reason = ""
            installment = Installment.objects.get(id=charge.installment_id, tenant_id=tenant.id)
            state = InstallmentPaymentState.objects.get(
                installment_id=installment.id, tenant_id=tenant.id
            )
            allocation = PaymentAllocation.objects.filter(transaction_id=fact.id).first()
            if mismatch:
                reason = "TRANSACTION_IDENTITY_CONFLICT"
            elif identity_error:
                reason = identity_error
            if not reason and event.currency != "BRL":
                reason = "CURRENCY_MISMATCH"
            elif not reason and event.amount_cents != Money(installment.amount, Currency.BRL).cents:
                reason = (
                    "PARTIAL_PAYMENT"
                    if event.amount_cents < Money(installment.amount, Currency.BRL).cents
                    else "OVERPAYMENT"
                )
            elif not reason and not allocation and state.status == "PAID":
                reason = "DUPLICATE_FINANCIAL_PAYMENT"
            elif (
                not reason
                and not allocation
                and agreement.status in {"SETTLED", "BREACHED", "CANCELLED"}
            ):
                reason = "TERMINAL_AGREEMENT"
            elif not reason and tenant.status != "ACTIVE":
                reason = "TENANT_SUSPENDED"
            elif (
                not reason
                and PaymentReconciliation.objects.filter(
                    tenant_id=tenant.id, charge_id=charge.id, status="DIVERGENT"
                ).exists()
            ):
                reason = "UNRESOLVED_DIVERGENCE"
            if not reason and not allocation:
                allocation = PaymentAllocation.objects.create(
                    tenant_id=tenant.id,
                    transaction_id=fact.id,
                    installment_id=installment.id,
                    agreement_id=agreement.id,
                    charge_id=charge.id,
                    amount_cents=fact.amount_cents,
                    created_at=self.clock(),
                )
                state.status, state.allocation_id, state.paid_at = (
                    "PAID",
                    allocation.id,
                    fact.confirmed_at,
                )
                state.version += 1
                state.updated_at = self.clock()
                state.save()
                emit(tenant.id, installment.id, "InstallmentPaid", allocation.id, state.version)
                audit("payment.allocation.create", tenant.id, allocation.id)
            PaymentReconciliation.objects.get_or_create(
                event_id=inbox.id,
                transaction_id=fact.id,
                status="DIVERGENT" if reason else "MATCHED",
                defaults={
                    "tenant_id": tenant.id,
                    "charge_id": charge.id,
                    "reason": reason or "EXACT",
                    "created_at": self.clock(),
                },
            )
            if (
                not mismatch
                and not reason.startswith(("ACCOUNT_", "CHARGE_"))
                and (charge.status != "CONFIRMED" or charge.external_id is None)
            ):
                from modules.payments.domain.contracts import ChargeStatus

                advance(charge, ChargeStatus.CONFIRMED, self.clock())
                charge.pix, charge.qr = "", ""
                charge.external_id = event.external_charge_id
                charge.save()
            if reason:
                emit(
                    tenant.id, charge.id, "PaymentReconciliationDivergent", inbox.id, charge.version
                )
            else:
                from modules.payments.infrastructure.overdue import consolidated

                assert allocation is not None
                try:
                    target = consolidated(agreement, self.clock(), inbox.id)
                except PaymentError:
                    # Missing commercial tolerance cannot authorize activation/regularization.
                    target = AgreementStatus(agreement.status)
                if target.value != agreement.status:
                    authority = PersistedPaymentAuthority(allocation.id, inbox.id)
                    DjangoAgreementLifecycle(authority, clock=self.clock).transition(
                        tenant.id,
                        agreement.id,
                        target,
                        agreement.version,
                        allocation.id,
                    )
                if (
                    target is AgreementStatus.SETTLED
                    and not SettlementHold.objects.filter(agreement_id=agreement.id).exists()
                ):
                    SettlementHold.objects.create(
                        tenant_id=tenant.id,
                        agreement_id=agreement.id,
                        debt_id=agreement.debt_id,
                        evidence_id=allocation.id,
                        balance_version=agreement.balance_version,
                        created_at=self.clock(),
                    )
                    emit(
                        tenant.id,
                        agreement.id,
                        "AgreementSettled",
                        allocation.id,
                        agreement.version + 1,
                    )
            self.done(inbox)
            audit(
                "payment.reconciliation.divergent" if reason else "payment.reconciliation.match",
                tenant.id,
                inbox.id,
            )
            return "DONE"

    def done(self, inbox):
        inbox.status, inbox.processed_at, inbox.failure_code = "DONE", self.clock(), ""
        inbox.save()

    def defer(self, inbox, code):
        inbox.failure_code = code
        inbox.next_attempt_at = self.clock() + timedelta(seconds=min(3600, 30 * 2**inbox.attempts))
        inbox.status = "BLOCKED" if inbox.attempts >= 8 else "PENDING"
        inbox.save()

    def query(self, charge_id, reader: PaymentTransactionReader):
        autocommit()
        charge = PaymentCharge.objects.get(id=charge_id)
        with transaction.atomic():
            Tenant.objects.select_for_update().get(id=charge.tenant_id)
            row, _ = PaymentQueryRecovery.objects.select_for_update().get_or_create(
                charge_id=charge.id,
                tenant_id=charge.tenant_id,
                defaults={"next_attempt_at": self.clock()},
            )
            if (
                row.attempts >= 8
                or row.next_attempt_at > self.clock()
                or (row.lease_until and row.lease_until > self.clock())
            ):
                return "DEFERRED"
            config = configuration(FinancialConfiguration.objects.get(id=charge.configuration_id))
            token = uuid4()
            row.attempt_id, row.lease_until = token, self.clock() + timedelta(seconds=60)
            row.attempts += 1
            row.save(update_fields=["attempt_id", "lease_until", "attempts"])
        failure = ""
        try:
            events = reader.transactions(
                ChargeQuery(charge.external_reference, charge.provider_key, config)
            )
            if type(events) is not tuple or len(events) > 100:
                raise PaymentError("invalid_transaction_query")
            for event in events:
                if (
                    type(event) is not VerifiedEvent
                    or event.configuration_id != config.id
                    or event.external_reference != charge.external_reference
                ):
                    raise PaymentError("transaction_query_scope_mismatch")
                self.process(self.receive(event))
        except (TimeoutError, ConnectionError):
            failure = "AMBIGUOUS"
        except GatewayError as error:
            failure = error.kind.value
        except PaymentError:
            failure = "INVALID_QUERY"
        with transaction.atomic():
            Tenant.objects.select_for_update().get(id=charge.tenant_id)
            row = PaymentQueryRecovery.objects.select_for_update().get(charge_id=charge.id)
            if row.attempt_id != token:
                return "FENCED"
            row.lease_until = None
            row.next_attempt_at = self.clock() + timedelta(seconds=min(3600, 30 * 2**row.attempts))
            row.failure_code = failure
            row.save(update_fields=["lease_until", "next_attempt_at", "failure_code"])
            charge.refresh_from_db()
            audit("payment.charge.recover", row.tenant_id, charge.id)
            emit(
                row.tenant_id,
                charge.id,
                "PaymentQueryUnavailable" if failure else "PaymentQueryCompleted",
                charge.id,
                charge.version,
            )
        return failure or "DONE"
