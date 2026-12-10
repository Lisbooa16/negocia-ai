"""There is deliberately no permissive runtime verification/delivery adapter."""

from uuid import UUID

from modules.consumer_access.domain.entities import ConsumerAccessError, ConsumerVerification


class UnavailableIdentityVerifier:
    def verify(self, evidence: str) -> ConsumerVerification:
        raise ConsumerAccessError("identity_unavailable", 503)


class UnavailableSecureDelivery:
    def deliver(self, verification: ConsumerVerification, credential: str) -> None:
        raise ConsumerAccessError("delivery_unavailable", 503)


class UnavailableRevocationAuthority:
    def authorize(self, tenant_id: UUID, resource_id: UUID, kind: str) -> None:
        raise ConsumerAccessError("operational_authorization_unavailable", 503)
