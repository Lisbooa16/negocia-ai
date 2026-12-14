from uuid import UUID

from django.db import transaction
from django.utils import timezone

from modules.agreements.application.ports import TransitionAuthority
from modules.agreements.domain.lifecycle import Agreement as Aggregate
from modules.agreements.domain.lifecycle import AgreementStatus
from modules.agreements.infrastructure.django.models import (
    Agreement,
    AgreementEvent,
    TransitionCommand,
)
from modules.audit.domain.enums import AuditActorKind
from modules.audit.infrastructure.correlation import correlation_id
from modules.audit.infrastructure.service import record
from modules.debts.infrastructure.django.models import Debt
from modules.negotiation.domain.session import NegotiationError
from modules.negotiation.infrastructure.django.models import NegotiationSession
from modules.tenancy.infrastructure.django.models import Tenant


class UnavailableTransitionAuthority:
    def authorize(self, tenant_id: UUID, agreement_id: UUID) -> UUID:
        raise NegotiationError("transition_authority_unavailable", 503)

    def evidence(self, *args):
        raise NegotiationError("evidence_unavailable", 503)


class DjangoAgreementLifecycle:
    """Internal integration only. Default composition denies every transition."""

    def __init__(self, authority: TransitionAuthority | None = None, clock=None):
        self.authority = authority or UnavailableTransitionAuthority()
        self.clock = clock or timezone.now

    def transition(self, tenant_id, agreement_id, target, expected, key):
        if (
            any(type(v) is not UUID for v in (tenant_id, agreement_id, key))
            or type(expected) is not int
            or expected < 1
            or not isinstance(target, AgreementStatus)
        ):
            raise NegotiationError("invalid_request", 400)
        with transaction.atomic():
            tenant = (
                Tenant.objects.select_for_update().filter(id=tenant_id, status="ACTIVE").first()
            )
            if tenant is None:
                raise NegotiationError("not_found", 404)
            actor = self.authority.authorize(tenant_id, agreement_id)
            if type(actor) is not UUID:
                raise NegotiationError("transition_authority_unavailable", 503)
            preliminary = Agreement.objects.filter(id=agreement_id, tenant_id=tenant_id).first()
            if preliminary is None:
                raise NegotiationError("not_found", 404)
            Debt.objects.select_for_update().get(id=preliminary.debt_id, tenant_id=tenant_id)
            NegotiationSession.objects.select_for_update().get(id=preliminary.session_id)
            row = Agreement.objects.select_for_update().get(id=agreement_id, tenant_id=tenant_id)
            prior = TransitionCommand.objects.filter(
                tenant_id=tenant_id, agreement_id=agreement_id, key=key
            ).first()
            if prior:
                if (prior.target, prior.expected_version) != (target, expected):
                    raise NegotiationError("idempotency_conflict")
                event = AgreementEvent.objects.get(
                    id=prior.event_id, tenant_id=tenant_id, agreement_id=agreement_id
                )
            else:
                now = self.clock()
                entity = Aggregate(
                    row.id,
                    row.tenant_id,
                    row.customer_id,
                    row.debt_id,
                    AgreementStatus(row.status),
                    row.version,
                    row.created_at,
                    row.updated_at,
                )
                evidence = self.authority.evidence(tenant_id, agreement_id, expected, target, now)
                updated = entity.transition(target, expected, now, evidence)
                event = AgreementEvent.objects.create(
                    tenant_id=tenant_id,
                    agreement_id=row.id,
                    sequence=updated.version,
                    state_before=row.status,
                    state_after=updated.status,
                    reason=evidence.reason,
                    actor_reference=actor,
                    evidence_reference=evidence.reference,
                    rule_version=evidence.rule_version,
                    correlation_id=correlation_id(),
                    occurred_at=now,
                )
                row.status, row.version, row.updated_at = updated.status, updated.version, now
                row.save(update_fields=["status", "version", "updated_at"])
                TransitionCommand.objects.create(
                    tenant_id=tenant_id,
                    agreement_id=agreement_id,
                    key=key,
                    expected_version=expected,
                    target=target,
                    event_id=event.id,
                    created_at=now,
                )
            record(
                "agreement.transition",
                actor_kind=AuditActorKind.SYSTEM,
                tenant_id=tenant_id,
                resource_id=agreement_id,
                mandatory=True,
            )
            return {
                "event_id": str(event.id),
                "status": event.state_after,
                "version": event.sequence,
                "replayed": prior is not None,
            }
