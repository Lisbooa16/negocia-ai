from collections.abc import Callable
from datetime import datetime
from uuid import UUID

from modules.consumer_access.application.context import ConsumerContext, require_consumer
from modules.consumer_access.application.ports.access import (
    ConsumerAccessStore,
    ConsumerRateLimiter,
    IdentityVerifier,
    RevocationAuthority,
    SecureGrantDelivery,
)
from modules.consumer_access.application.ports.debt_reader import (
    ConsumerDebt,
    ConsumerDebtPage,
    ConsumerDebtReader,
)
from modules.consumer_access.domain.entities import ConsumerAccessError, uuid_required


class IssueGrant:
    def __init__(
        self,
        verifier: IdentityVerifier,
        delivery: SecureGrantDelivery,
        store: ConsumerAccessStore,
        generate: Callable[[], str],
    ) -> None:
        self.verifier, self.delivery, self.store, self.generate = (
            verifier,
            delivery,
            store,
            generate,
        )

    def execute(self, evidence: str) -> UUID:
        # No provider network calls while holding tenant/business locks.
        try:
            verification = self.verifier.verify(evidence)
        except Exception:
            raise ConsumerAccessError("identity_unavailable", 503) from None
        verification.__post_init__()
        token = self.generate()
        grant_id = self.store.issue(verification, token)
        try:
            self.delivery.deliver(verification, token)
        except Exception:
            # Failure must never leave an active grant. Failure of revocation is surfaced.
            self.store.cancel_delivery(token)
            raise ConsumerAccessError("delivery_unavailable", 503) from None
        return grant_id


class ExchangeGrant:
    def __init__(self, store: ConsumerAccessStore, limiter: ConsumerRateLimiter) -> None:
        self.store, self.limiter = store, limiter

    def execute(self, token: str, origin: str) -> tuple[str, datetime]:
        self.limiter.consume(token, origin)
        return self.store.exchange(token)


class ResolveConsumerContext:
    def __init__(self, store: ConsumerAccessStore) -> None:
        self.store = store

    def execute(self, credential: str) -> ConsumerContext:
        return self.store.resolve(credential)


class RevokeConsumerAccess:
    def __init__(self, authority: RevocationAuthority, store: ConsumerAccessStore) -> None:
        self.authority, self.store = authority, store

    def execute(self, tenant_id: UUID, resource_id: UUID, kind: str) -> None:
        uuid_required(tenant_id, resource_id)
        if kind not in ("grant", "verification"):
            raise ValueError("Invalid revocation resource")
        self.authority.authorize(tenant_id, resource_id, kind)
        self.store.revoke(tenant_id, resource_id, kind)


class LogoutConsumer:
    def __init__(self, store: ConsumerAccessStore) -> None:
        self.store = store

    def execute(self, credential: str) -> None:
        self.store.logout(credential)


class ListConsumerDebts:
    def __init__(self, reader: ConsumerDebtReader) -> None:
        self.reader = reader

    def execute(
        self, context: ConsumerContext, offset: int = 0, limit: int = 20
    ) -> ConsumerDebtPage:
        require_consumer(context)
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
            raise ConsumerAccessError("invalid_pagination", 400)
        return self.reader.list_page(context, offset, limit)


class GetConsumerDebt:
    def __init__(self, reader: ConsumerDebtReader) -> None:
        self.reader = reader

    def execute(self, context: ConsumerContext, debt_id: UUID) -> ConsumerDebt:
        require_consumer(context)
        uuid_required(debt_id)
        return self.reader.get_by_id(context, debt_id)
