from uuid import UUID

from django.db.models import F, OuterRef, Subquery

from modules.consumer_access.application.context import ConsumerContext, require_consumer
from modules.consumer_access.application.ports.debt_reader import ConsumerDebt, ConsumerDebtPage
from modules.consumer_access.domain.entities import ConsumerAccessError
from modules.consumer_access.infrastructure.store import DjangoConsumerAccessStore, consumer_event
from modules.debts.infrastructure.django.models import Debt, DebtBalanceVersion


class DjangoConsumerDebtReader:
    """Reauthenticate the session under tenant-first locks for EVERY read.

    Even a manually constructed context cannot authorize a read. The caller's
    principal must equal the persisted session scope. Locks cover SQL and mandatory
    audit commit. An already committed response cannot be retroactively cancelled.
    """

    @staticmethod
    def _query(context):
        p = context.principal
        latest = DebtBalanceVersion.objects.filter(
            tenant_id=p.tenant_id, debt_id=OuterRef("id")
        ).order_by("-version")
        return (
            Debt.objects.filter(
                tenant_id=p.tenant_id,
                tenant__status="ACTIVE",
                status="OPEN",
                contract__tenant_id=p.tenant_id,
                contract__customer_id=p.customer_id,
                contract__customer__tenant_id=p.tenant_id,
                contract__creditor_id=F("creditor_id"),
                creditor__tenant_id=p.tenant_id,
                creditor__status="ACTIVE",
                portfolio__tenant_id=p.tenant_id,
                portfolio__status="ACTIVE",
                portfolio__creditor_id=F("creditor_id"),
            )
            .select_related("creditor")
            .annotate(
                snapshot_version=Subquery(latest.values("version")[:1]),
                snapshot_amount=Subquery(latest.values("outstanding_amount")[:1]),
                snapshot_status=Subquery(latest.values("status")[:1]),
                snapshot_currency=Subquery(latest.values("currency")[:1]),
            )
            .order_by("created_at", "id")
        )

    @staticmethod
    def _entity(row):
        if (
            row.snapshot_version != row.balance_version
            or row.snapshot_amount != row.outstanding_amount
            or row.snapshot_status != row.status
            or row.snapshot_currency != row.currency
        ):
            raise ConsumerAccessError("financial_state_unavailable", 503)
        return ConsumerDebt(
            row.id,
            row.creditor.display_name or row.creditor.legal_name,
            row.outstanding_amount,
            row.currency,
            row.due_date,
            row.balance_version,
        )

    def list_page(self, context: ConsumerContext, offset: int, limit: int) -> ConsumerDebtPage:
        require_consumer(context)
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
            raise ConsumerAccessError("invalid_pagination", 400)
        with DjangoConsumerAccessStore().authenticated(context.credential) as authenticated:
            if authenticated.principal != context.principal:
                raise ConsumerAccessError()
            rows = self._query(authenticated)
            count = rows.count()
            result = tuple(self._entity(row) for row in rows[offset : offset + limit])
            consumer_event(
                "consumer.debt.list", authenticated.principal, authenticated.principal.session_id
            )
            return ConsumerDebtPage(result, count, offset, limit)

    def get_by_id(self, context: ConsumerContext, debt_id: UUID) -> ConsumerDebt:
        require_consumer(context)
        if not isinstance(debt_id, UUID):
            raise ConsumerAccessError("not_found", 404)
        with DjangoConsumerAccessStore().authenticated(context.credential) as authenticated:
            if authenticated.principal != context.principal:
                raise ConsumerAccessError()
            row = self._query(authenticated).filter(id=debt_id).first()
            if row is None:
                raise ConsumerAccessError("not_found", 404)
            result = self._entity(row)
            consumer_event("consumer.debt.read", authenticated.principal, row.id)
            return result
