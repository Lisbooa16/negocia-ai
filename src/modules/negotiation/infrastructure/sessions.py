from collections.abc import Callable
from contextlib import contextmanager
from datetime import datetime, timedelta
from hashlib import sha256
from uuid import UUID

from django.conf import settings
from django.utils import timezone

from modules.audit.infrastructure.correlation import correlation_id
from modules.consumer_access.application.context import ConsumerContext, require_consumer
from modules.consumer_access.domain.entities import ConsumerAccessError
from modules.consumer_access.infrastructure.debt_reader import DjangoConsumerDebtReader
from modules.consumer_access.infrastructure.store import DjangoConsumerAccessStore, consumer_event
from modules.debts.infrastructure.django.models import Debt
from modules.negotiation.application.sessions import SessionResult
from modules.negotiation.domain.session import (
    OPERATING,
    EventType,
    NegotiationError,
    NegotiationSession,
    SessionStatus,
)
from modules.negotiation.infrastructure.django.models import NegotiationCommand, NegotiationEvent
from modules.negotiation.infrastructure.django.models import NegotiationSession as Session


def entity(row: Session) -> NegotiationSession:
    try:
        values = {name: getattr(row, name) for name in NegotiationSession.__dataclass_fields__}
        values["status"] = SessionStatus(row.status)
        return NegotiationSession(**values)
    except (ValueError, TypeError):
        raise NegotiationError("invalid_session", 503) from None


class DjangoSessionRepository:
    def __init__(self, clock: Callable[[], datetime] | None = None):
        self.clock = clock or timezone.now

    @contextmanager
    def authorized(self, context, *, debt_id=None, session_id=None):
        require_consumer(context)
        with DjangoConsumerAccessStore().authenticated(context.credential) as authenticated:
            if authenticated.principal != context.principal:
                raise ConsumerAccessError()
            p = authenticated.principal
            if session_id is not None:
                preliminary = Session.objects.filter(
                    id=session_id, tenant_id=p.tenant_id, customer_id=p.customer_id
                ).first()
                if preliminary is None:
                    raise ConsumerAccessError("not_found", 404)
                debt_id = preliminary.debt_id
            # Same visibility contract as NEG-25, then a financial lock. Tenant is
            # held throughout, so compliant creditor/portfolio writers cannot race.
            visible = DjangoConsumerDebtReader._query(authenticated).filter(id=debt_id).first()
            if visible is None:
                raise ConsumerAccessError("not_found", 404)
            DjangoConsumerDebtReader._entity(visible)
            debt = Debt.objects.select_for_update().get(id=visible.id, tenant_id=p.tenant_id)
            yield authenticated, debt

    @staticmethod
    def event(row, context, kind, now, before=None, revision_id=None, reason=None):
        if reason is None and kind == EventType.SESSION_CLOSED:
            reason = "CONSUMER_REQUEST"
        if reason is None and kind == EventType.SESSION_EXPIRED:
            reason = "SESSION_EXPIRED"
        if revision_id is None and kind in (
            EventType.OFFER_GENERATED,
            EventType.COUNTER_OFFER_GENERATED,
        ):
            revision_id = row.current_revision_id
        row.event_seq += 1
        NegotiationEvent.objects.create(
            tenant_id=row.tenant_id,
            customer_id=row.customer_id,
            debt_id=row.debt_id,
            session_id=row.id,
            seq=row.event_seq,
            occurred_at=now,
            kind=kind,
            actor_verification_id=context.principal.verification_id,
            correlation_id=correlation_id(),
            state_before=before,
            state_after=row.status,
            revision_id=revision_id,
            reason=reason,
        )
        row.save(update_fields=["event_seq"])

    def transition(self, row, context, target, expected, now, kind):
        updated = entity(row).transition(target, expected, now)
        before = row.status
        row.status, row.version, row.updated_at = (
            updated.status,
            updated.version,
            updated.updated_at,
        )
        row.save(update_fields=["status", "version", "updated_at", "current_revision_id"])
        self.event(row, context, kind, now, before)

    @staticmethod
    def command(context, debt_id, operation, key, intent):
        record = NegotiationCommand.objects.filter(
            tenant_id=context.principal.tenant_id,
            customer_id=context.principal.customer_id,
            debt_id=debt_id,
            operation=operation,
            key=key,
        ).first()
        if record and record.intent != intent:
            raise NegotiationError("idempotency_conflict")
        return record

    @staticmethod
    def save_command(row, operation, key, intent, now, revision_id=None, hmac_key_version=None):
        NegotiationCommand.objects.create(
            tenant_id=row.tenant_id,
            customer_id=row.customer_id,
            debt_id=row.debt_id,
            session_id=row.id,
            operation=operation,
            key=key,
            intent=intent,
            hmac_key_version=hmac_key_version,
            created_at=now,
            revision_id=revision_id,
        )

    def start(self, context: ConsumerContext, debt_id: UUID, key: UUID) -> SessionResult:
        with self.authorized(context, debt_id=debt_id) as (authenticated, debt):
            now = self.clock()
            if now < debt.updated_at:
                raise NegotiationError("invalid_clock", 503)
            intent = sha256(str(debt_id).encode("ascii")).hexdigest()
            command = self.command(authenticated, debt.id, "START", key, intent)
            row: Session | None
            if command:
                row = Session.objects.select_for_update().get(id=command.session_id)
            else:
                from modules.payments.infrastructure.settlement import settlement_pending

                if settlement_pending(debt.tenant_id, debt.id):
                    raise NegotiationError("financial_settlement_pending")
                row = (
                    Session.objects.select_for_update()
                    .filter(debt_id=debt.id, status__in=OPERATING)
                    .first()
                )
                if row and entity(row).expired(now):
                    self.transition(
                        row,
                        authenticated,
                        SessionStatus.EXPIRED,
                        row.version,
                        now,
                        EventType.SESSION_EXPIRED,
                    )
                    consumer_event("negotiation.expire", authenticated.principal, row.id)
                    row = None
                if row is None:
                    row = Session.objects.create(
                        tenant_id=debt.tenant_id,
                        customer_id=authenticated.principal.customer_id,
                        debt_id=debt.id,
                        contract_id=debt.contract_id,
                        status=SessionStatus.OPEN,
                        opened_at=now,
                        updated_at=now,
                        expires_at=now + timedelta(seconds=settings.NEGOTIATION_TTL_SECONDS),
                        actor_verification_id=authenticated.principal.verification_id,
                    )
                    self.event(row, authenticated, EventType.SESSION_OPENED, now)
                self.save_command(row, "START", key, intent, now)
            assert row is not None
            consumer_event("negotiation.start", authenticated.principal, row.id)
            return SessionResult(entity(row), entity(row).expired(now), command is not None)

    def get(self, context: ConsumerContext, session_id: UUID) -> SessionResult:
        with self.authorized(context, session_id=session_id) as (authenticated, _):
            row = Session.objects.select_for_update().get(id=session_id)
            result = SessionResult(entity(row), entity(row).expired(self.clock()))
            consumer_event("negotiation.read", authenticated.principal, row.id)
            return result

    def close(
        self, context: ConsumerContext, session_id: UUID, expected: int, key: UUID
    ) -> SessionResult:
        with self.authorized(context, session_id=session_id) as (authenticated, debt):
            row = Session.objects.select_for_update().get(id=session_id)
            now = self.clock()
            intent = sha256(f"{session_id}:{expected}".encode("ascii")).hexdigest()
            command = self.command(authenticated, debt.id, "CLOSE", key, intent)
            if not command:
                expired = entity(row).expired(now)
                self.transition(
                    row,
                    authenticated,
                    SessionStatus.EXPIRED if expired else SessionStatus.CLOSED,
                    expected,
                    now,
                    EventType.SESSION_EXPIRED if expired else EventType.SESSION_CLOSED,
                )
                self.save_command(row, "CLOSE", key, intent, now)
            consumer_event("negotiation.close", authenticated.principal, row.id)
            return SessionResult(entity(row), entity(row).expired(now), command is not None)
