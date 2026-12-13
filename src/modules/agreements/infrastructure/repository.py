"""Atomic acceptance, with historical authorization before creation preconditions."""

from contextlib import contextmanager
from hmac import compare_digest
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from django.conf import settings
from django.utils import timezone

from modules.agreements.domain.consent import AcceptedPayment, AcceptOfferCommand, AgreementTerms
from modules.agreements.infrastructure.django.models import (
    Agreement,
    AgreementCommand,
    AgreementEvent,
    Consent,
    Installment,
    OutboxEvent,
)
from modules.agreements.infrastructure.lookup import DjangoActiveAgreementLookup
from modules.audit.domain.enums import AuditActorKind, AuditTargetType
from modules.audit.infrastructure.correlation import correlation_id
from modules.audit.infrastructure.service import record
from modules.consumer_access.application.context import require_consumer
from modules.consumer_access.domain.entities import ConsumerAccessError
from modules.consumer_access.infrastructure.debt_reader import DjangoConsumerDebtReader
from modules.consumer_access.infrastructure.store import DjangoConsumerAccessStore, consumer_event
from modules.debts.infrastructure.django.models import Debt
from modules.negotiation.application.eligibility import EligibilityReason
from modules.negotiation.domain.session import EventType, NegotiationError, SessionStatus
from modules.negotiation.infrastructure.django.models import (
    NegotiationSession,
    OfferOption,
    OfferRevision,
)
from modules.negotiation.infrastructure.offers import DjangoOfferRepository
from modules.tenancy.infrastructure.django.models import Creditor


class DjangoAgreementRepository:
    def __init__(self, clock=None):
        self.clock = clock or timezone.now
        self.offers = DjangoOfferRepository(DjangoActiveAgreementLookup(), self.clock)

    @contextmanager
    def authenticated(self, context):
        require_consumer(context)
        with DjangoConsumerAccessStore().authenticated(context.credential) as authenticated:
            if authenticated.principal != context.principal:
                raise ConsumerAccessError()
            yield authenticated

    @staticmethod
    def scope(authenticated):
        return dict(
            tenant_id=authenticated.principal.tenant_id,
            customer_id=authenticated.principal.customer_id,
        )

    def validated_terms(self, authenticated, session_id, revision_id, option_id, expected=None):
        scope = self.scope(authenticated)
        preliminary = NegotiationSession.objects.filter(id=session_id, **scope).first()
        if preliminary is None:
            raise ConsumerAccessError("not_found", 404)
        visible = (
            DjangoConsumerDebtReader._query(authenticated).filter(id=preliminary.debt_id).first()
        )
        if visible is None:
            raise ConsumerAccessError("not_found", 404)
        DjangoConsumerDebtReader._entity(visible)
        debt = Debt.objects.select_for_update().get(id=visible.id, tenant_id=scope["tenant_id"])
        now = self.clock()
        reason, resolution = self.offers.check(authenticated, debt, preliminary, now)
        row = NegotiationSession.objects.select_for_update().get(id=preliminary.id, **scope)
        if expected is not None and row.version != expected:
            raise NegotiationError("version_conflict")
        if reason is not EligibilityReason.ELIGIBLE:
            raise NegotiationError(
                reason.value.lower(),
                503 if reason is EligibilityReason.AGREEMENT_CHECK_UNAVAILABLE else 409,
            )
        revision = OfferRevision.objects.filter(id=revision_id, session_id=row.id, **scope).first()
        if revision is None:
            raise ConsumerAccessError("not_found", 404)
        # Shared NEG-6 effective validity includes PricingValidator once per option.
        presented = self.offers.present(row, revision, now, reason, resolution)
        if presented["status"] != "CURRENT":
            raise NegotiationError("offer_not_current")
        option = OfferOption.objects.filter(
            id=option_id, session_id=row.id, revision_id=revision.id
        ).first()
        if option is None:
            raise ConsumerAccessError("not_found", 404)
        public = next(item for item in presented["options"] if item["id"] == str(option.id))
        # Read the already validated closed snapshot, without a second pricing calculation.
        from modules.negotiation.infrastructure.snapshots import decode

        financial = decode(option.snapshot["financial"])
        creditor = Creditor.objects.get(id=debt.creditor_id, tenant_id=debt.tenant_id)
        terms = AgreementTerms(
            debt.tenant_id,
            scope["customer_id"],
            creditor.id,
            creditor.display_name or creditor.legal_name,
            debt.id,
            debt.external_reference,
            row.id,
            row.version,
            revision.id,
            option.id,
            revision.policy_id,
            revision.policy_version_id,
            revision.balance_version,
            debt.original_amount,
            financial.discount.base.amount,
            financial.discount.nominal_pct,
            financial.discount.discount.amount,
            option.exact_total,
            option.payable_total,
            option.adjustment,
            public["mode"],
            financial.plan.down_payment.amount,
            tuple(
                AcceptedPayment(i, p.kind.value, p.installment_index, p.amount.amount, p.due_date)
                for i, p in enumerate(financial.schedule.items, 1)
            ),
            revision.expires_at,
        )
        return row, debt, terms, now

    def terms(self, context, session_id, revision_id, option_id):
        with self.authenticated(context) as authenticated:
            row, _, terms, _ = self.validated_terms(
                authenticated, session_id, revision_id, option_id
            )
            p = authenticated.principal
            record(
                "agreement.terms.read",
                actor_kind=AuditActorKind.CONSUMER,
                consumer_actor_id=p.customer_id,
                consumer_session_id=p.session_id,
                tenant_id=p.tenant_id,
                resource_id=row.id,
                target_type=AuditTargetType.NEGOTIATION,
                mandatory=True,
            )
            return {"terms": terms.payload(), "terms_hash": terms.digest()}

    def accept(self, context, command: AcceptOfferCommand) -> dict[str, object]:
        if type(command) is not AcceptOfferCommand:
            raise NegotiationError("invalid_request", 400)
        command.__post_init__()
        with self.authenticated(context) as authenticated:
            scope = self.scope(authenticated)
            # Historical authorization intentionally does not use OPEN debt visibility.
            session = NegotiationSession.objects.filter(id=command.session_id, **scope).first()
            if session is None:
                raise ConsumerAccessError("not_found", 404)
            prior = AgreementCommand.objects.filter(
                **scope, debt_id=session.debt_id, operation="ACCEPT", key=command.idempotency_key
            ).first()
            if prior:
                if not compare_digest(prior.intent, command.intent()):
                    raise NegotiationError("idempotency_conflict")
                agreement = Agreement.objects.get(id=prior.agreement_id, **scope)
                receipt = self.receipt_payload(agreement)
                consumer_event("agreement.accept", authenticated.principal, agreement.id)
                return {
                    "id": str(agreement.id),
                    "status": agreement.status,
                    "version": agreement.version,
                    "replayed": True,
                    "receipt": receipt,
                }
            row, debt, terms, now = self.validated_terms(
                authenticated,
                command.session_id,
                command.offer_revision_id,
                command.offer_option_id,
                command.expected_session_version,
            )
            if not compare_digest(terms.digest(), command.terms_hash):
                raise NegotiationError("terms_conflict")
            agreement_id, consent_id = uuid4(), uuid4()
            # The circular relationship is checked at commit by a constraint trigger.
            agreement = Agreement.objects.create(
                id=agreement_id,
                **scope,
                creditor_id=debt.creditor_id,
                debt_id=debt.id,
                contract_id=debt.contract_id,
                session_id=row.id,
                revision_id=terms.revision_id,
                option_id=terms.option_id,
                consent_id=consent_id,
                policy_id=terms.policy_id,
                policy_version_id=terms.policy_version_id,
                balance_version=terms.balance_version,
                exact_total=terms.exact_total,
                payable_total=terms.payable_total,
                conversion_adjustment=terms.conversion_adjustment,
                terms_hash=terms.digest(),
                terms_schema_version=terms.schema_version,
                created_at=now,
                updated_at=now,
            )
            Consent.objects.create(
                id=consent_id,
                **scope,
                debt_id=debt.id,
                agreement_id=agreement.id,
                session_id=row.id,
                revision_id=terms.revision_id,
                option_id=terms.option_id,
                verification_id=authenticated.principal.verification_id,
                consumer_session_id=authenticated.principal.session_id,
                accepted_at=now,
                terms_hash=terms.digest(),
                terms=terms.payload(),
            )
            Installment.objects.bulk_create(
                [
                    Installment(
                        tenant_id=row.tenant_id,
                        agreement_id=agreement.id,
                        sequence=p.sequence,
                        payment_kind=p.kind,
                        installment_index=p.index,
                        amount=p.amount,
                        due_date=p.due_date,
                        created_at=now,
                    )
                    for p in terms.payments
                ]
            )
            self.offers.transition(
                row,
                authenticated,
                SessionStatus.OFFER_ACCEPTED,
                row.version,
                now,
                EventType.OFFER_ACCEPTED,
            )
            self.offers.transition(
                row,
                authenticated,
                SessionStatus.AGREEMENT_CREATED,
                row.version,
                now,
                EventType.AGREEMENT_CREATED,
            )
            AgreementEvent.objects.create(
                tenant_id=row.tenant_id,
                agreement_id=agreement.id,
                sequence=1,
                state_after=agreement.status,
                reason="AGREEMENT_CREATED",
                actor_reference=authenticated.principal.verification_id,
                correlation_id=correlation_id(),
                occurred_at=now,
            )
            AgreementCommand.objects.create(
                **scope,
                debt_id=debt.id,
                agreement_id=agreement.id,
                key=command.idempotency_key,
                intent=command.intent(),
                created_at=now,
            )
            OutboxEvent.objects.create(
                tenant_id=row.tenant_id,
                aggregate_id=agreement.id,
                occurred_at=now,
                correlation_id=correlation_id(),
                payload={
                    "schema_version": 1,
                    "agreement_id": str(agreement.id),
                    "debt_id": str(debt.id),
                    "consent_id": str(consent_id),
                },
            )
            consumer_event("agreement.accept", authenticated.principal, agreement.id)
            consumer_event("agreement.create", authenticated.principal, agreement.id)
            committed_at = self.clock()
            if committed_at < now:
                raise NegotiationError("invalid_clock", 503)
            if (
                committed_at >= min(terms.expires_at, row.expires_at)
                or terms.payments[0].due_date
                < committed_at.astimezone(ZoneInfo(settings.BUSINESS_TIME_ZONE)).date()
            ):
                raise NegotiationError("offer_expired")
            return {
                "id": str(agreement.id),
                "status": agreement.status,
                "version": agreement.version,
                "replayed": False,
                "receipt": self.receipt_payload(agreement),
            }

    @staticmethod
    def receipt_payload(agreement):
        consent = Consent.objects.filter(
            id=agreement.consent_id,
            agreement_id=agreement.id,
            tenant_id=agreement.tenant_id,
            customer_id=agreement.customer_id,
        ).first()
        if consent is None:
            raise NegotiationError("agreement_state_unavailable", 503)
        terms = AgreementTerms.restore(consent.terms)
        if (
            not compare_digest(terms.digest(), consent.terms_hash)
            or consent.terms_hash != agreement.terms_hash
            or (
                terms.tenant_id,
                terms.customer_id,
                terms.debt_id,
                terms.session_id,
                terms.revision_id,
                terms.option_id,
                terms.policy_id,
                terms.policy_version_id,
                terms.balance_version,
                terms.schema_version,
                terms.exact_total,
                terms.payable_total,
                terms.conversion_adjustment,
            )
            != (
                agreement.tenant_id,
                agreement.customer_id,
                agreement.debt_id,
                agreement.session_id,
                agreement.revision_id,
                agreement.option_id,
                agreement.policy_id,
                agreement.policy_version_id,
                agreement.balance_version,
                agreement.terms_schema_version,
                agreement.exact_total,
                agreement.payable_total,
                agreement.conversion_adjustment,
            )
        ):
            raise NegotiationError("agreement_state_unavailable", 503)
        rows = list(
            Installment.objects.filter(
                tenant_id=agreement.tenant_id, agreement_id=agreement.id
            ).order_by("sequence")
        )
        if len(rows) != len(terms.payments) or any(
            (r.sequence, r.payment_kind, r.installment_index, r.amount, r.due_date, r.currency)
            != (p.sequence, p.kind, p.index, p.amount, p.due_date, "BRL")
            for r, p in zip(rows, terms.payments, strict=True)
        ):
            raise NegotiationError("agreement_state_unavailable", 503)
        public = terms.payload()
        # The accepted hash covers the complete closed terms; receipt has a separate immutable envelope.
        return {
            "schema_version": 1,
            "agreement_id": str(agreement.id),
            "accepted_at": consent.accepted_at.isoformat(),
            "terms_hash": consent.terms_hash,
            "terms": public,
        }

    def get(self, context, agreement_id, *, receipt=False):
        if type(agreement_id) is not UUID:
            raise ConsumerAccessError("not_found", 404)
        with self.authenticated(context) as authenticated:
            agreement = Agreement.objects.filter(
                id=agreement_id, **self.scope(authenticated)
            ).first()
            if agreement is None:
                raise ConsumerAccessError("not_found", 404)
            accepted = self.receipt_payload(agreement)
            consumer_event(
                "agreement.receipt.read" if receipt else "agreement.read",
                authenticated.principal,
                agreement.id,
            )
            if receipt:
                return accepted
            return {
                "id": str(agreement.id),
                "status": agreement.status,
                "version": agreement.version,
                "receipt": accepted,
            }
