from modules.tenancy.application.ports.creditor_repository import CreditorRepository
from modules.tenancy.application.tenant_context import TenantContext, require_context
from modules.tenancy.domain.entities import Creditor
from modules.tenancy.domain.enums import CreditorStatus
from modules.tenancy.domain.exceptions import InvalidAttributesError


class ListCreditorsPage:
    def __init__(self, creditors: CreditorRepository) -> None:
        self.creditors = creditors

    def execute(
        self,
        context: TenantContext,
        status: CreditorStatus | None,
        offset: int,
        limit: int,
    ) -> tuple[list[Creditor], int]:
        require_context(context)
        if offset < 0 or not 1 <= limit <= 100:
            raise InvalidAttributesError("Invalid pagination")
        return self.creditors.list_page(context, status, offset, limit)
