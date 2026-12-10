from datetime import datetime
from typing import Protocol
from uuid import UUID

from modules.consumer_access.application.context import ConsumerContext
from modules.consumer_access.domain.entities import ConsumerVerification


class IdentityVerifier(Protocol):
    def verify(self, evidence: str) -> ConsumerVerification:
        """Authenticate source, signature, identity/tenant binding, expiry and revocation.

        Evidence is opaque to the application. A JSON verified flag is insufficient.
        Returned references must be non-personal provider-generated technical IDs.
        """
        ...


class SecureGrantDelivery(Protocol):
    def deliver(self, verification: ConsumerVerification, credential: str) -> None:
        """Deliver only through a channel already bound to the verified identity."""
        ...


class RevocationAuthority(Protocol):
    def authorize(self, tenant_id: UUID, resource_id: UUID, kind: str) -> None:
        """Authenticate a trusted operational caller and its exact revocation scope."""
        ...


class ConsumerAccessStore(Protocol):
    def issue(self, verification: ConsumerVerification, token: str) -> UUID: ...
    def exchange(self, token: str) -> tuple[str, datetime]: ...
    def resolve(self, credential: str) -> ConsumerContext: ...
    def logout(self, credential: str) -> None: ...
    def cancel_delivery(self, token: str) -> None: ...
    def revoke(self, tenant_id: UUID, resource_id: UUID, kind: str) -> None: ...


class ConsumerRateLimiter(Protocol):
    def consume(self, identifier: str, origin: str, *, reading: bool = False) -> None: ...
