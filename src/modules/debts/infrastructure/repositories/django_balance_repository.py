import logging
from datetime import UTC, datetime
from uuid import UUID

from modules.debts.application.ports.balance_repository import BalanceVersionPage
from modules.debts.domain.balance_update import BalanceUpdateCommand, BalanceUpdateResult
from modules.debts.domain.balance_version import BalanceReason, BalanceSource, DebtBalanceVersion
from modules.debts.domain.contract import validate_identity
from modules.debts.domain.debt import DebtStatus
from modules.debts.domain.exceptions import (
    BalanceConflictError,
    DebtNotFoundError,
    FinancialStateUnavailableError,
    InvalidFinancialError,
)
from modules.debts.domain.monetary_amount import Currency
from modules.debts.infrastructure.django import models
from modules.debts.infrastructure.repositories.django_debt_repository import entity
from modules.identity.infrastructure.security.audit import security_event
from modules.identity.infrastructure.security.authorized_operation import authorized_operation
from modules.tenancy.application.tenant_context import TenantContext, require_context

logger = logging.getLogger("negocia.debts")


def snapshot_entity(row: models.DebtBalanceVersion) -> DebtBalanceVersion:
    return DebtBalanceVersion(
        id=row.id,
        tenant_id=row.tenant_id,
        debt_id=row.debt_id,
        version=row.version,
        outstanding_amount=row.outstanding_amount,
        currency=Currency(row.currency),
        status=DebtStatus(row.status),
        occurred_at=row.occurred_at,
        source=BalanceSource(row.source),
        actor_id=row.actor_id,
        external_update_reference=row.external_update_reference,
        previous_outstanding_amount=row.previous_outstanding_amount,
        previous_status=DebtStatus(row.previous_status) if row.previous_status else None,
        reason_code=BalanceReason(row.reason_code) if row.reason_code else None,
    )


class DjangoBalanceRepository:
    """Atomic financial port. Authorization locks precede Debt even for non-HTTP callers."""

    def apply_update(
        self, context: TenantContext, debt_id: UUID, command: BalanceUpdateCommand
    ) -> BalanceUpdateResult:
        require_context(context)
        validate_identity(debt_id)
        if context.actor_id is None:
            raise InvalidFinancialError("Administrative actor required")
        command.__post_init__()
        with authorized_operation(
            context.actor_id, str(context.tenant_id), "debt:balance:update", write=True
        ):
            row = (
                models.Debt.objects.select_for_update()
                .filter(tenant_id=context.tenant_id, pk=debt_id)
                .first()
            )
            if row is None:
                raise DebtNotFoundError("Debt not found")
            history = models.DebtBalanceVersion.objects.filter(
                tenant_id=context.tenant_id, debt_id=debt_id
            )
            original = history.filter(
                external_update_reference=command.external_update_reference
            ).first()
            if original is not None:
                snapshot = snapshot_entity(original)
                if not command.matches(snapshot):
                    raise BalanceConflictError("idempotency_conflict")
                return BalanceUpdateResult(snapshot, True)
            if command.expected_version != row.balance_version:
                raise BalanceConflictError("version_conflict")
            latest = history.order_by("-version").first()
            if latest is None or any(
                getattr(row, left) != getattr(latest, right)
                for left, right in (
                    ("balance_version", "version"),
                    ("outstanding_amount", "outstanding_amount"),
                    ("currency", "currency"),
                    ("status", "status"),
                )
            ):
                logger.error("financial_state_unavailable debt_id=%s", debt_id)
                raise FinancialStateUnavailableError()
            updated, snapshot = command.apply(
                entity(row), context.actor_id, max(datetime.now(UTC), latest.occurred_at)
            )
            models.DebtBalanceVersion.objects.create(
                **{name: getattr(snapshot, name) for name in snapshot.__dataclass_fields__}
            )
            models.Debt.objects.filter(pk=row.pk, tenant_id=context.tenant_id).update(
                outstanding_amount=updated.outstanding_amount,
                status=updated.status,
                balance_version=updated.balance_version,
                updated_at=updated.updated_at,
            )
            security_event(
                "debt.balance.update",
                actor_id=context.actor_id,
                tenant_id=context.tenant_id,
                resource_id=debt_id,
                mandatory=True,
            )
            return BalanceUpdateResult(snapshot, False)

    def list_versions(
        self, context: TenantContext, debt_id: UUID, offset: int, limit: int
    ) -> BalanceVersionPage:
        require_context(context)
        validate_identity(debt_id)
        if context.actor_id is None:
            raise InvalidFinancialError("Administrative actor required")
        if type(offset) is not int or type(limit) is not int or offset < 0 or not 1 <= limit <= 100:
            raise InvalidFinancialError("Invalid pagination")
        with authorized_operation(
            context.actor_id, str(context.tenant_id), "debt:history:read", write=False
        ):
            if not models.Debt.objects.filter(pk=debt_id, tenant_id=context.tenant_id).exists():
                raise DebtNotFoundError("Debt not found")
            rows = models.DebtBalanceVersion.objects.filter(
                tenant_id=context.tenant_id, debt_id=debt_id
            ).order_by("-version")
            return BalanceVersionPage(
                tuple(snapshot_entity(row) for row in rows[offset : offset + limit]),
                rows.count(),
                offset,
                limit,
            )
