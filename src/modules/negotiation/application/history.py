from typing import Protocol
from uuid import UUID

from modules.consumer_access.application.context import ConsumerContext, require_consumer
from modules.negotiation.application.sessions import identifiers
from modules.negotiation.domain.session import NegotiationError
from modules.tenancy.application.tenant_context import TenantContext, require_context


def pagination(after: int, limit: int) -> None:
    if (
        type(after) is not int
        or not 0 <= after <= 2147483647
        or type(limit) is not int
        or not 1 <= limit <= 100
    ):
        raise NegotiationError("invalid_pagination", 400)


class HistoryRepository(Protocol):
    def consumer_history(
        self, context: ConsumerContext, session_id: UUID, after: int, limit: int
    ) -> dict[str, object]: ...
    def staff_history(
        self, context: TenantContext, session_id: UUID, after: int, limit: int
    ) -> dict[str, object]: ...


class GetNegotiationHistory:
    def __init__(self, repository: HistoryRepository):
        self.repository = repository

    def execute(
        self, context: ConsumerContext, session_id: UUID, after: int = 0, limit: int = 20
    ) -> dict[str, object]:
        require_consumer(context)
        identifiers(session_id)
        pagination(after, limit)
        return self.repository.consumer_history(context, session_id, after, limit)


class GetStaffNegotiationHistory:
    def __init__(self, repository: HistoryRepository):
        self.repository = repository

    def execute(
        self, context: TenantContext, session_id: UUID, after: int = 0, limit: int = 20
    ) -> dict[str, object]:
        require_context(context)
        identifiers(session_id)
        pagination(after, limit)
        return self.repository.staff_history(context, session_id, after, limit)
