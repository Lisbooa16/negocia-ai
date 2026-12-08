from typing import Protocol
from uuid import UUID

from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.domain.entities import Creditor
from modules.tenancy.domain.enums import CreditorStatus


class CreditorRepository(Protocol):
    """Require valid scope and an active tenant on every operation.

    Mutations must atomically lock and revalidate the owning tenant. Missing and
    out-of-scope resources must have identical not-found behavior. No ORM handles
    or unscoped operations may escape through this port.
    """

    def create(self, context: TenantContext, creditor: Creditor) -> Creditor: ...
    def get_by_id(self, context: TenantContext, creditor_id: UUID) -> Creditor: ...
    def get_by_external_reference(self, context: TenantContext, reference: str) -> Creditor: ...
    def list_by_tenant(
        self, context: TenantContext, status: CreditorStatus | None = None
    ) -> list[Creditor]: ...
    def update_status(
        self, context: TenantContext, creditor_id: UUID, status: CreditorStatus
    ) -> Creditor: ...

    def update(
        self,
        context: TenantContext,
        creditor_id: UUID,
        *,
        legal_name: str | None = None,
        display_name: str | None = None,
        status: CreditorStatus | None = None,
    ) -> Creditor: ...

    def list_page(
        self,
        context: TenantContext,
        status: CreditorStatus | None,
        offset: int,
        limit: int,
    ) -> tuple[list[Creditor], int]: ...
