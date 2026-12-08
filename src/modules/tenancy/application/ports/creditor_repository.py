from typing import Protocol
from uuid import UUID

from modules.tenancy.domain.entities import Creditor
from modules.tenancy.domain.enums import CreditorStatus


class CreditorRepository(Protocol):
    """Mutations must atomically lock and validate the owning tenant."""

    def create(self, creditor: Creditor) -> Creditor: ...
    def get_by_id(self, tenant_id: UUID, creditor_id: UUID) -> Creditor: ...
    def get_by_external_reference(self, tenant_id: UUID, reference: str) -> Creditor: ...
    def list_by_tenant(
        self, tenant_id: UUID, status: CreditorStatus | None = None
    ) -> list[Creditor]: ...
    def update_status(
        self, tenant_id: UUID, creditor_id: UUID, status: CreditorStatus
    ) -> Creditor: ...
