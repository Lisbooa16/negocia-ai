from datetime import timedelta
from hashlib import sha256
from hmac import new as hmac_new
from zoneinfo import ZoneInfo

from django.conf import settings

from modules.consumer_access.infrastructure.store import consumer_event
from modules.negotiation.application.eligibility import EligibilityReason
from modules.negotiation.domain.counteroffers import counteroffer
from modules.negotiation.domain.offers import initial_alternatives
from modules.negotiation.domain.session import OPERATING, EventType, NegotiationError, SessionStatus
from modules.negotiation.infrastructure.django.models import (
    NegotiationEvent,
    OfferOption,
    OfferRevision,
)
from modules.negotiation.infrastructure.django.models import NegotiationSession as Session
from modules.negotiation.infrastructure.eligibility import DjangoEligibilityRepository
from modules.negotiation.infrastructure.sessions import entity
from modules.negotiation.infrastructure.snapshots import dump, load
from modules.policy.infrastructure.django.models import NegotiationPolicyVersion


class DjangoOfferRepository(DjangoEligibilityRepository):
    def check_option(self, context, session_id, option_id, expected, revision_id):
        with self.authorized(context, session_id=session_id) as (authenticated, debt):
            now = self.clock()
            row = Session.objects.get(id=session_id)
            reason, resolution = self.check(authenticated, debt, row, now)
            row = Session.objects.select_for_update().get(id=row.id)
            option = OfferOption.objects.filter(
                id=option_id, session_id=row.id, revision_id=revision_id
            ).first()
            status = "NOT_FOUND"
            if option:
                revision = OfferRevision.objects.get(id=revision_id, session_id=row.id)
                status = self.present(row, revision, now, reason, resolution)["status"]
                if status == "CURRENT" and row.version != expected:
                    status = "STALE"
                if status == "CURRENT" and reason is not EligibilityReason.ELIGIBLE:
                    status = "NOT_ELIGIBLE"
            consumer_event("negotiation.offer.read", authenticated.principal, row.id)
            return status

    def refresh(self, context, command):
        with self.authorized(context, session_id=command.session_id) as (authenticated, debt):
            now = self.clock()
            row = Session.objects.get(id=command.session_id)
            reason, resolution = self.check(authenticated, debt, row, now)
            row = Session.objects.select_for_update().get(id=row.id)
            intent = sha256(
                f"{row.id}:{command.expected_session_version}:{command.expected_offer_revision}:{command.first_payment_date}".encode()
            ).hexdigest()
            prior = self.command(authenticated, debt.id, "REFRESH", command.key, intent)
            if prior:
                if prior.revision_id is None:
                    result = {"reason": "NO_FEASIBLE_OFFER", "replayed": True}
                else:
                    revision = OfferRevision.objects.get(id=prior.revision_id, session_id=row.id)
                    result = self.present(row, revision, now, reason, resolution, True)
            else:
                if (
                    row.version != command.expected_session_version
                    or row.current_revision_id != command.expected_offer_revision
                ):
                    raise NegotiationError("version_conflict")
                if reason is not EligibilityReason.ELIGIBLE:
                    raise NegotiationError(
                        reason.value.lower(),
                        503 if reason is EligibilityReason.AGREEMENT_CHECK_UNAVAILABLE else 409,
                    )
                previous = OfferRevision.objects.get(id=row.current_revision_id, session_id=row.id)
                effective = self.present(row, previous, now, reason, resolution)["status"]
                if effective == "CURRENT":
                    raise NegotiationError("refresh_not_required")
                if (
                    effective == "EXPIRED"
                    and not NegotiationEvent.objects.filter(
                        session_id=row.id, revision_id=previous.id, kind=EventType.OFFER_EXPIRED
                    ).exists()
                ):
                    self.event(
                        row,
                        authenticated,
                        EventType.OFFER_EXPIRED,
                        now,
                        row.status,
                        revision_id=previous.id,
                    )
                alternatives = initial_alternatives(resolution, command.first_payment_date)
                revision = None
                if alternatives.options:
                    revision = self.persist_revision(
                        authenticated, debt, row, now, resolution, alternatives.options, "INITIAL"
                    )
                    result = self.present(row, revision, now, reason, resolution)
                else:
                    self.event(
                        row,
                        authenticated,
                        EventType.NO_FEASIBLE_OPTION,
                        now,
                        row.status,
                        reason="NO_FEASIBLE_OFFER",
                    )
                    result = {"reason": "NO_FEASIBLE_OFFER", "replayed": False}
                self.save_command(
                    row, "REFRESH", command.key, intent, now, revision.id if revision else None
                )
            consumer_event("negotiation.offer.generate", authenticated.principal, row.id)
            return result

    def counter(self, context, command):
        with self.authorized(context, session_id=command.session_id) as (authenticated, debt):
            now = self.clock()
            row = Session.objects.get(id=command.session_id)
            reason, resolution = self.check(authenticated, debt, row, now)
            row = Session.objects.select_for_update().get(id=row.id)
            secret = settings.NEGOTIATION_IDEMPOTENCY_HMAC_KEY
            if (
                not isinstance(secret, str)
                or len(secret) < 32
                or secret
                in (
                    settings.SECRET_KEY,
                    settings.CONSUMER_RATE_HMAC_KEY,
                    settings.LOGIN_RATE_HMAC_KEY,
                    settings.CUSTOMER_CPF_HMAC_KEY,
                )
            ):
                raise NegotiationError("idempotency_unavailable", 503)
            canonical = f"{row.id}:{command.expected_session_version}:{command.expected_offer_revision}:{command.budget.monthly:.2f}:{command.budget.down_payment:.2f}:{command.first_payment_date}"
            intent = hmac_new(secret.encode(), canonical.encode(), "sha256").hexdigest()
            prior = self.command(authenticated, debt.id, "COUNTER", command.key, intent)
            if prior:
                if prior.revision_id is None:
                    result = {"reason": "NO_FEASIBLE_COUNTEROFFER", "replayed": True}
                else:
                    revision = OfferRevision.objects.get(id=prior.revision_id, session_id=row.id)
                    result = self.present(row, revision, now, reason, resolution, True)
            else:
                if (
                    row.version != command.expected_session_version
                    or row.current_revision_id != command.expected_offer_revision
                ):
                    raise NegotiationError("version_conflict")
                if reason is not EligibilityReason.ELIGIBLE:
                    raise NegotiationError(
                        reason.value.lower(),
                        503 if reason is EligibilityReason.AGREEMENT_CHECK_UNAVAILABLE else 409,
                    )
                search = counteroffer(resolution, command.budget, command.first_payment_date)
                revision = None
                if search.option is None:
                    self.event(
                        row,
                        authenticated,
                        EventType.NO_FEASIBLE_OPTION,
                        now,
                        row.status,
                        reason="NO_FEASIBLE_COUNTEROFFER",
                    )
                    result = {"reason": "NO_FEASIBLE_COUNTEROFFER", "replayed": False}
                else:
                    revision = self.persist_revision(
                        authenticated, debt, row, now, resolution, (search.option,), "COUNTER"
                    )
                    result = self.present(row, revision, now, reason, resolution)
                self.save_command(
                    row, "COUNTER", command.key, intent, now, revision.id if revision else None
                )
            consumer_event("negotiation.offer.counter", authenticated.principal, row.id)
            return result

    def handoff(self, context, session_id, expected, key):
        with self.authorized(context, session_id=session_id) as (authenticated, debt):
            row = Session.objects.select_for_update().get(id=session_id)
            now = self.clock()
            intent = sha256(f"{row.id}:{expected}".encode()).hexdigest()
            prior = self.command(authenticated, debt.id, "HANDOFF", key, intent)
            if not prior:
                if type(expected) is not int or row.version != expected:
                    raise NegotiationError("version_conflict")
                if row.status not in OPERATING or entity(row).expired(now):
                    raise NegotiationError("session_terminal")
                self.event(row, authenticated, EventType.HANDOFF_REQUESTED, now, row.status)
                self.save_command(row, "HANDOFF", key, intent, now)
            consumer_event("negotiation.handoff", authenticated.principal, row.id)
            return {"requested": True, "replayed": prior is not None}

    def status(self, row, revision, now, reason, resolution):
        return self.present(row, revision, now, reason, resolution)["status"]

    def _revision_status(self, row, revision, now, reason, resolution):
        if revision.id != row.current_revision_id:
            return "SUPERSEDED"
        if now >= revision.expires_at or entity(row).expired(now):
            return "EXPIRED"
        if now < revision.as_of:
            raise NegotiationError("invalid_clock", 503)
        if reason is EligibilityReason.AGREEMENT_CHECK_UNAVAILABLE:
            return "UNAVAILABLE"
        if reason is not EligibilityReason.ELIGIBLE or row.status not in OPERATING:
            return "STALE"
        if not resolution or not resolution.selected or not resolution.context:
            return "STALE"
        if (revision.policy_version_id, revision.balance_version) != (
            resolution.selected.policy_version.id,
            resolution.context.balance_version,
        ):
            return "STALE"
        return "CURRENT"

    def present(self, row, revision, now, reason, resolution, replayed=False):
        options = []
        status = self._revision_status(row, revision, now, reason, resolution)
        for option in OfferOption.objects.filter(
            revision_id=revision.id, session_id=row.id
        ).order_by("mode"):
            financial = load(option.snapshot)
            plan = financial.plan
            original = financial.discount.provenance.resolution
            if (
                original.context is None
                or original.selected is None
                or (
                    original.context.debt_id != row.debt_id
                    or original.context.tenant_id != row.tenant_id
                    or original.context.balance_version != revision.balance_version
                    or original.context.as_of != revision.as_of
                    or original.context.business_date != revision.business_date
                    or original.selected.policy.id != revision.policy_id
                    or original.selected.policy_version.id != revision.policy_version_id
                    or plan.mode != option.mode
                    or plan.exact_total.amount != option.exact_total
                    or plan.total.amount != option.payable_total
                    or plan.conversion_adjustment != option.adjustment
                )
            ):
                raise NegotiationError("offer_state_unavailable", 503)
            if (
                status == "CURRENT"
                and resolution
                and resolution.selected
                and resolution.context
                and (
                    resolution.selected.policy_version != original.selected.policy_version
                    or resolution.context.due_date != original.context.due_date
                    or resolution.context.outstanding_amount != original.context.outstanding_amount
                )
            ):
                status = "STALE"
            if (
                financial.schedule.items[0].due_date
                < now.astimezone(ZoneInfo("America/Sao_Paulo")).date()
                and status == "CURRENT"
            ):
                status = "STALE"
            options.append(
                {
                    "id": str(option.id),
                    "mode": plan.mode.value,
                    "discount_pct": str(financial.discount.nominal_pct),
                    "exact_total": str(plan.exact_total.amount),
                    "payable_total": str(plan.total.amount),
                    "rounding_adjustment": str(plan.conversion_adjustment),
                    "down_payment": str(plan.down_payment.amount),
                    "payments": [
                        {
                            "kind": p.kind.value,
                            "index": p.installment_index,
                            "amount": str(p.amount.amount),
                            "due_date": p.due_date.isoformat(),
                        }
                        for p in financial.schedule.items
                    ],
                }
            )
        if not 1 <= len(options) <= 2:
            raise NegotiationError("offer_state_unavailable", 503)
        return {
            "id": str(revision.id),
            "version": revision.version,
            "session_version": row.version,
            "source": revision.source,
            "as_of": revision.as_of.isoformat(),
            "expires_at": revision.expires_at.isoformat(),
            "status": status,
            "replayed": replayed,
            "options": options,
        }

    def current(self, context, session_id):
        with self.authorized(context, session_id=session_id) as (authenticated, debt):
            now = self.clock()
            row = Session.objects.get(id=session_id)
            reason, resolution = self.check(authenticated, debt, row, now)
            if row.current_revision_id is None:
                raise NegotiationError("not_found", 404)
            revision = OfferRevision.objects.get(id=row.current_revision_id, session_id=row.id)
            result = self.present(row, revision, now, reason, resolution)
            consumer_event("negotiation.offer.read", authenticated.principal, row.id)
            return result

    @staticmethod
    def expiry(row, resolution, now):
        version = resolution.selected.policy_version
        deadlines = [now + timedelta(hours=version.terms.offer_expiry_hours), row.expires_at]
        if version.effective_until:
            deadlines.append(version.effective_until)
        next_start = (
            NegotiationPolicyVersion.objects.filter(
                tenant_id=row.tenant_id,
                policy_id=version.policy_id,
                status="PUBLISHED",
                effective_from__gt=now,
            )
            .order_by("effective_from")
            .values_list("effective_from", flat=True)
            .first()
        )
        if next_start:
            deadlines.append(next_start)
        expiry = min(deadlines)
        if expiry <= now:
            raise NegotiationError("offer_expired")
        return expiry

    def persist_revision(self, authenticated, debt, row, now, resolution, options, source):
        prior = OfferRevision.objects.filter(session_id=row.id).order_by("-version").first()
        revision = OfferRevision.objects.create(
            tenant_id=row.tenant_id,
            customer_id=row.customer_id,
            debt_id=row.debt_id,
            session_id=row.id,
            version=prior.version + 1 if prior else 1,
            source=source,
            as_of=now,
            expires_at=self.expiry(row, resolution, now),
            business_date=resolution.context.business_date,
            policy_id=resolution.selected.policy.id,
            policy_version_id=resolution.selected.policy_version.id,
            balance_version=debt.balance_version,
            previous_revision_id=row.current_revision_id,
        )
        for financial in options:
            OfferOption.objects.create(
                session_id=row.id,
                revision_id=revision.id,
                mode=financial.plan.mode,
                exact_total=financial.plan.exact_total.amount,
                payable_total=financial.plan.total.amount,
                adjustment=financial.plan.conversion_adjustment,
                snapshot=dump(financial),
            )
        if row.current_revision_id:
            self.event(
                row,
                authenticated,
                EventType.OFFER_SUPERSEDED,
                now,
                row.status,
                revision_id=row.current_revision_id,
            )
        row.current_revision_id = revision.id
        target = SessionStatus.OFFER_GENERATED if source == "INITIAL" else SessionStatus.NEGOTIATING
        if row.status == SessionStatus.NEGOTIATING:
            target = SessionStatus.NEGOTIATING
        self.transition(
            row,
            authenticated,
            target,
            row.version,
            now,
            EventType.OFFER_GENERATED if source == "INITIAL" else EventType.COUNTER_OFFER_GENERATED,
        )
        return revision

    def initial(self, context, command):
        with self.authorized(context, session_id=command.session_id) as (authenticated, debt):
            now = self.clock()
            row = Session.objects.get(id=command.session_id)
            reason, resolution = self.check(authenticated, debt, row, now)
            row = Session.objects.select_for_update().get(id=row.id)
            intent = sha256(
                f"{row.id}:{command.expected_session_version}:{command.first_payment_date}".encode()
            ).hexdigest()
            prior = self.command(authenticated, debt.id, "INITIAL", command.key, intent)
            if prior:
                if prior.revision_id is None:
                    consumer_event("negotiation.offer.generate", authenticated.principal, row.id)
                    return {"reason": "NO_FEASIBLE_OFFER", "replayed": True}
                revision = OfferRevision.objects.get(id=prior.revision_id, session_id=row.id)
                result = self.present(row, revision, now, reason, resolution, True)
            else:
                if command.expected_session_version != row.version:
                    raise NegotiationError("version_conflict")
                if reason is not EligibilityReason.ELIGIBLE:
                    raise NegotiationError(
                        reason.value.lower(),
                        503 if reason is EligibilityReason.AGREEMENT_CHECK_UNAVAILABLE else 409,
                    )
                if row.current_revision_id:
                    revision = OfferRevision.objects.get(
                        id=row.current_revision_id, session_id=row.id
                    )
                    if (
                        revision.source != "INITIAL"
                        or self.status(row, revision, now, reason, resolution) != "CURRENT"
                    ):
                        raise NegotiationError("explicit_refresh_required")
                else:
                    self.persist(authenticated, debt, row, now, reason, resolution)
                    alternatives = initial_alternatives(resolution, command.first_payment_date)
                    if not alternatives.options:
                        self.event(
                            row, authenticated, EventType.NO_FEASIBLE_OPTION, now, row.status
                        )
                        self.save_command(row, "INITIAL", command.key, intent, now)
                        consumer_event(
                            "negotiation.offer.generate", authenticated.principal, row.id
                        )
                        return {"reason": "NO_FEASIBLE_OFFER", "replayed": False}
                    revision = self.persist_revision(
                        authenticated, debt, row, now, resolution, alternatives.options, "INITIAL"
                    )
                self.save_command(row, "INITIAL", command.key, intent, now, revision.id)
                result = self.present(row, revision, now, reason, resolution)
            consumer_event("negotiation.offer.generate", authenticated.principal, row.id)
            return result
