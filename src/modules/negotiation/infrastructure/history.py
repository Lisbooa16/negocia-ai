from modules.audit.infrastructure.service import record
from modules.consumer_access.domain.entities import ConsumerAccessError
from modules.consumer_access.infrastructure.store import consumer_event
from modules.debts.infrastructure.django.models import Debt
from modules.identity.infrastructure.security.authorized_operation import authorized_operation
from modules.negotiation.application.history import pagination
from modules.negotiation.domain.session import NegotiationError
from modules.negotiation.infrastructure.django.models import NegotiationEvent, NegotiationSession
from modules.negotiation.infrastructure.sessions import DjangoSessionRepository, entity
from modules.tenancy.application.tenant_context import require_context


class DjangoHistoryRepository(DjangoSessionRepository):
    @staticmethod
    def page(row, after, limit, staff=False):
        pagination(after, limit)
        fields = [
            "id",
            "seq",
            "occurred_at",
            "kind",
            "channel",
            "state_before",
            "state_after",
            "revision_id",
            "reason",
        ]
        if staff:
            fields += ["actor_kind", "correlation_id"]
        rows = list(
            NegotiationEvent.objects.filter(
                tenant_id=row.tenant_id,
                customer_id=row.customer_id,
                debt_id=row.debt_id,
                session_id=row.id,
                seq__gt=after,
            )
            .order_by("seq")
            .values(*fields)[: limit + 1]
        )
        more = len(rows) > limit
        results = rows[:limit]
        return {"results": results, "next_after": results[-1]["seq"] if more else None}

    def consumer_history(self, context, session_id, after, limit):
        pagination(after, limit)
        with self.authorized(context, session_id=session_id) as (authenticated, _):
            row = NegotiationSession.objects.get(id=session_id)
            entity(row).expired(self.clock())
            result = self.page(row, after, limit)
            consumer_event("negotiation.history.read", authenticated.principal, row.id)
            return result

    def staff_history(self, context, session_id, after, limit):
        require_context(context)
        pagination(after, limit)
        if context.actor_id is None:
            raise NegotiationError("access_denied", 403)
        with authorized_operation(
            context.actor_id, str(context.tenant_id), "negotiation:history:read", write=True
        ) as authenticated:
            row = NegotiationSession.objects.filter(
                id=session_id, tenant_id=authenticated.tenant_id
            ).first()
            if row is None:
                raise ConsumerAccessError("not_found", 404)
            Debt.objects.select_for_update().get(id=row.debt_id, tenant_id=authenticated.tenant_id)
            row = NegotiationSession.objects.select_for_update().get(id=row.id)
            result = self.page(row, after, limit, staff=True)
            record(
                "negotiation.history.read",
                actor_id=authenticated.actor_id,
                tenant_id=authenticated.tenant_id,
                resource_id=row.id,
                mandatory=True,
            )
            return result
