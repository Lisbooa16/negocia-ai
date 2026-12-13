from datetime import datetime
from typing import Protocol
from uuid import UUID

from modules.agreements.domain.consent import AcceptOfferCommand
from modules.agreements.domain.lifecycle import AgreementStatus, TransitionEvidence
from modules.consumer_access.application.context import ConsumerContext, require_consumer


class AgreementRepository(Protocol):
    def accept(
        self, context: ConsumerContext, command: AcceptOfferCommand
    ) -> dict[str, object]: ...


class AcceptOffer:
    def __init__(self, repository: AgreementRepository):
        self.repository = repository

    def execute(self, context: ConsumerContext, command: AcceptOfferCommand) -> dict[str, object]:
        require_consumer(context)
        command.__post_init__()
        return self.repository.accept(context, command)


class TransitionAuthority(Protocol):
    """Must authorize the technical caller and return reconciled, scoped facts.

    Implementations cannot perform network I/O while locks are held. Missing
    payment facts or approved cancellation/breach rules must fail closed.
    """

    def authorize(self, tenant_id: UUID, agreement_id: UUID) -> UUID: ...

    def evidence(
        self,
        tenant_id: UUID,
        agreement_id: UUID,
        expected: int,
        target: AgreementStatus,
        now: datetime,
    ) -> TransitionEvidence: ...
