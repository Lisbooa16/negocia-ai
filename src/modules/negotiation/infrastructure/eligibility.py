from datetime import datetime
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from django.conf import settings

from modules.consumer_access.application.context import ConsumerContext
from modules.consumer_access.infrastructure.store import consumer_event
from modules.debts.infrastructure.django.models import DebtBalanceVersion
from modules.negotiation.application.eligibility import (
    ActiveAgreementLookup,
    AgreementState,
    EligibilityReason,
    EligibilityResult,
)
from modules.negotiation.domain.session import OPERATING, EventType, NegotiationError, SessionStatus
from modules.negotiation.infrastructure.django.models import EligibilityDecision
from modules.negotiation.infrastructure.django.models import NegotiationSession as Session
from modules.negotiation.infrastructure.sessions import DjangoSessionRepository, entity
from modules.policy.domain.policy_resolver import PolicyResolver
from modules.policy.domain.selection_context import PolicySelectionContext
from modules.policy.infrastructure.repositories.candidate_selection import select_policy_candidates
from modules.shared.domain.currency import Currency


class UnavailableAgreementLookup:
    def lookup(self, tenant_id: UUID, debt_id: UUID) -> AgreementState:
        return AgreementState.UNAVAILABLE


class DjangoEligibilityRepository(DjangoSessionRepository):
    def __init__(self, agreements: ActiveAgreementLookup | None = None, clock=None):
        super().__init__(clock)
        if agreements is None:
            from modules.agreements.infrastructure.lookup import DjangoActiveAgreementLookup

            agreements = DjangoActiveAgreementLookup()
        self.agreements = agreements

    def resolve(self, authenticated, debt, now):
        snapshot = (
            DebtBalanceVersion.objects.filter(tenant_id=debt.tenant_id, debt_id=debt.id)
            .order_by("-version")
            .first()
        )
        if snapshot is None or now < max(debt.updated_at, snapshot.occurred_at):
            raise NegotiationError("financial_state_unavailable", 503)
        if (debt.balance_version, debt.outstanding_amount, debt.status, debt.currency) != (
            snapshot.version,
            snapshot.outstanding_amount,
            snapshot.status,
            snapshot.currency,
        ):
            raise NegotiationError("financial_state_unavailable", 503)
        selection = PolicySelectionContext(
            debt.tenant_id,
            debt.id,
            debt.creditor_id,
            debt.portfolio_id,
            debt.outstanding_amount,
            Currency(debt.currency),
            debt.balance_version,
            debt.due_date,
            now.astimezone(ZoneInfo(settings.BUSINESS_TIME_ZONE)).date(),
            now,
        )
        return PolicyResolver().resolve(
            select_policy_candidates(authenticated.principal.tenant_id, selection)
        )

    def check(self, authenticated, debt, row, now):
        from modules.payments.infrastructure.settlement import settlement_pending

        if settlement_pending(debt.tenant_id, debt.id):
            return EligibilityReason.FINANCIAL_SETTLEMENT_PENDING, None
        if entity(row).expired(now):
            return EligibilityReason.SESSION_EXPIRED, None
        if row.status not in OPERATING:
            return EligibilityReason.SESSION_TERMINAL, None
        resolution = self.resolve(authenticated, debt, now)
        agreement = self.agreements.lookup(debt.tenant_id, debt.id)
        if agreement is AgreementState.UNAVAILABLE:
            return EligibilityReason.AGREEMENT_CHECK_UNAVAILABLE, resolution
        if agreement is AgreementState.ACTIVE:
            return EligibilityReason.ACTIVE_AGREEMENT, resolution
        if agreement is not AgreementState.NONE:
            raise NegotiationError("agreement_check_unavailable", 503)
        return EligibilityReason.ELIGIBLE if resolution.selected else EligibilityReason(
            resolution.status
        ), resolution

    def persist(self, authenticated, debt, row, now, reason, resolution):
        before = row.status
        if reason is EligibilityReason.ELIGIBLE and row.status == SessionStatus.OPEN:
            updated = entity(row).transition(SessionStatus.ELIGIBILITY_CHECKED, row.version, now)
            row.status, row.version, row.updated_at = (
                updated.status,
                updated.version,
                updated.updated_at,
            )
            row.save(update_fields=["status", "version", "updated_at"])
        decision = EligibilityDecision.objects.create(
            id=uuid4(),
            tenant_id=row.tenant_id,
            customer_id=row.customer_id,
            debt_id=row.debt_id,
            session_id=row.id,
            reason=reason,
            balance_version=debt.balance_version,
            policy_version_id=resolution.selected.policy_version.id
            if resolution and resolution.selected
            else None,
            as_of=now,
            business_date=now.astimezone(ZoneInfo(settings.BUSINESS_TIME_ZONE)).date(),
            actor_verification_id=authenticated.principal.verification_id,
        )
        self.event(row, authenticated, EventType.ELIGIBILITY_EVALUATED, now, before, reason=reason)
        consumer_event("negotiation.eligibility", authenticated.principal, row.id)
        return EligibilityResult(
            decision.id, row.id, reason, now, decision.business_date, resolution
        )

    def evaluate(
        self, context: ConsumerContext, session_id: UUID, expected: int
    ) -> EligibilityResult:
        with self.authorized(context, session_id=session_id) as (authenticated, debt):
            now: datetime = self.clock()
            # Policy reads occur before locking the negotiation aggregate. Tenant
            # already serializes publication, balances and all consumer mutations.
            row = Session.objects.get(id=session_id)
            reason, resolution = self.check(authenticated, debt, row, now)
            row = Session.objects.select_for_update().get(id=session_id)
            if expected != row.version:
                raise NegotiationError("version_conflict")
            return self.persist(authenticated, debt, row, now, reason, resolution)
