from modules.agreements.infrastructure.django.models import Agreement
from modules.agreements.infrastructure.repository import DjangoAgreementRepository
from modules.audit.domain.enums import AuditActorKind
from modules.audit.infrastructure.service import record


class DjangoAgreementReader:
    def page(self, context, offset, limit, session_id=None):
        repository = DjangoAgreementRepository()
        with repository.authenticated(context) as authenticated:
            rows = Agreement.objects.filter(**repository.scope(authenticated)).order_by(
                "created_at", "id"
            )
            if session_id is not None:
                rows = rows.filter(session_id=session_id)
            count = rows.count()
            result = [
                {
                    "id": str(row.id),
                    "status": row.status,
                    "session_id": str(row.session_id),
                    "payable_total": format(row.payable_total, ".2f"),
                    "created_at": row.created_at,
                }
                for row in rows[offset : offset + limit]
            ]
            p = authenticated.principal
            record(
                "agreement.read",
                actor_kind=AuditActorKind.CONSUMER,
                consumer_actor_id=p.customer_id,
                consumer_session_id=p.session_id,
                tenant_id=p.tenant_id,
                mandatory=True,
            )
            return {"count": count, "offset": offset, "limit": limit, "results": result}
