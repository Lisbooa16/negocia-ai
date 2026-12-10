from contextlib import contextmanager
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from modules.audit.domain.enums import AuditActorKind
from modules.audit.infrastructure.service import record
from modules.consumer_access.application.context import ConsumerContext
from modules.consumer_access.application.ports.access import RevocationAuthority
from modules.consumer_access.domain.entities import (
    ConsumerAccessError,
    ConsumerPrincipal,
    ConsumerVerification,
)
from modules.consumer_access.infrastructure.django.models import (
    ConsumerGrant as Grant,
)
from modules.consumer_access.infrastructure.django.models import (
    ConsumerSession as Session,
)
from modules.consumer_access.infrastructure.django.models import (
    ConsumerVerification as Verification,
)
from modules.consumer_access.infrastructure.providers import UnavailableRevocationAuthority
from modules.consumer_access.infrastructure.security.credentials import digest, generate_session
from modules.debts.infrastructure.django.models import Customer
from modules.tenancy.infrastructure.django.models import Tenant


def consumer_event(action: str, principal: ConsumerPrincipal, resource_id: UUID) -> None:
    record(
        action,
        actor_kind=AuditActorKind.CONSUMER,
        consumer_actor_id=principal.customer_id,
        consumer_session_id=principal.session_id,
        tenant_id=principal.tenant_id,
        resource_id=resource_id,
        mandatory=True,
    )


class DjangoConsumerAccessStore:
    """Trusted persistence adapter. No HTTP endpoint exposes issue/revoke.

    Resolve/read authenticate the persisted credential, including direct callers.
    Operational revoke additionally requires a scoped authenticated authority.
    issue must only be composed behind IdentityVerifier; no runtime verifier exists.
    """

    def __init__(self, authority: RevocationAuthority | None = None):
        self.authority = authority or UnavailableRevocationAuthority()

    @staticmethod
    def _parents(tenant_id: UUID, customer_id: UUID):
        tenant = Tenant.objects.select_for_update().filter(id=tenant_id).first()
        customer = (
            Customer.objects.select_for_update().filter(id=customer_id, tenant_id=tenant_id).first()
        )
        if tenant is None or customer is None:
            raise ConsumerAccessError()
        return tenant, customer

    def issue(self, verification: ConsumerVerification, token: str) -> UUID:
        verification.__post_init__()
        token_digest = digest(token, "cg")
        with transaction.atomic():
            tenant, _ = self._parents(verification.tenant_id, verification.customer_id)
            now = timezone.now()
            if (
                tenant.status != "ACTIVE"
                or verification.status != "VERIFIED"
                or verification.verified_at > now
                or verification.expires_at <= now
            ):
                raise ConsumerAccessError()
            # A provider assertion is single-use. Existing revoked evidence is never reactivated.
            if Verification.objects.filter(
                provider=verification.provider, evidence_reference=verification.evidence_reference
            ).exists():
                raise ConsumerAccessError()
            Verification.objects.create(
                **{name: getattr(verification, name) for name in verification.__dataclass_fields__}
            )
            record(
                "consumer.verification.confirm",
                actor_kind=AuditActorKind.SYSTEM,
                tenant_id=verification.tenant_id,
                resource_id=verification.id,
                mandatory=True,
            )
            grant = Grant.objects.create(
                id=uuid4(),
                tenant_id=verification.tenant_id,
                customer_id=verification.customer_id,
                verification_id=verification.id,
                token_digest=token_digest,
                issued_at=now,
                expires_at=min(
                    now + timedelta(seconds=settings.CONSUMER_GRANT_TTL_SECONDS),
                    verification.expires_at,
                ),
                status="ISSUED",
            )
            record(
                "consumer.grant.issue",
                actor_kind=AuditActorKind.SYSTEM,
                tenant_id=grant.tenant_id,
                resource_id=grant.id,
                mandatory=True,
            )
        return grant.id

    @staticmethod
    def _valid_verification(verification, tenant, now):
        if (
            tenant.status != "ACTIVE"
            or verification is None
            or verification.status != "VERIFIED"
            or verification.revoked_at is not None
            or not verification.verified_at <= now < verification.expires_at
        ):
            raise ConsumerAccessError()

    def exchange(self, token: str) -> tuple[str, datetime]:
        token_digest = digest(token, "cg")
        preliminary = Grant.objects.filter(token_digest=token_digest).first()
        if preliminary is None:
            raise ConsumerAccessError()
        with transaction.atomic():
            tenant, _ = self._parents(preliminary.tenant_id, preliminary.customer_id)
            verification = (
                Verification.objects.select_for_update()
                .filter(
                    id=preliminary.verification_id,
                    tenant_id=tenant.id,
                    customer_id=preliminary.customer_id,
                )
                .first()
            )
            grant = (
                Grant.objects.select_for_update()
                .filter(
                    id=preliminary.id,
                    tenant_id=tenant.id,
                    customer_id=preliminary.customer_id,
                    verification_id=preliminary.verification_id,
                    token_digest=token_digest,
                )
                .first()
            )
            now = timezone.now()
            self._valid_verification(verification, tenant, now)
            assert verification is not None
            if (
                grant is None
                or grant.status != "ISSUED"
                or grant.revoked_at is not None
                or grant.consumed_at is not None
                or not grant.issued_at <= now < grant.expires_at
                or grant.expires_at > verification.expires_at
            ):
                raise ConsumerAccessError()
            credential = generate_session()
            session = Session.objects.create(
                id=uuid4(),
                tenant_id=tenant.id,
                customer_id=grant.customer_id,
                verification_id=verification.id,
                grant_id=grant.id,
                session_digest=digest(credential, "cs"),
                created_at=now,
                expires_at=min(
                    now + timedelta(seconds=settings.CONSUMER_SESSION_TTL_SECONDS),
                    verification.expires_at,
                ),
            )
            grant.status, grant.consumed_at = "CONSUMED", now
            grant.save(update_fields=["status", "consumed_at"])
            principal = self._principal(session)
            consumer_event("consumer.grant.consume", principal, grant.id)
        return credential, session.expires_at

    @staticmethod
    def _principal(session) -> ConsumerPrincipal:
        return ConsumerPrincipal(
            session.tenant_id,
            session.customer_id,
            session.verification_id,
            session.grant_id,
            session.id,
        )

    @contextmanager
    def authenticated(self, credential: str):
        session_digest = digest(credential, "cs")
        preliminary = Session.objects.filter(session_digest=session_digest).first()
        if preliminary is None:
            raise ConsumerAccessError()
        with transaction.atomic():
            tenant, _ = self._parents(preliminary.tenant_id, preliminary.customer_id)
            verification = (
                Verification.objects.select_for_update()
                .filter(
                    id=preliminary.verification_id,
                    tenant_id=tenant.id,
                    customer_id=preliminary.customer_id,
                )
                .first()
            )
            grant = (
                Grant.objects.select_for_update()
                .filter(
                    id=preliminary.grant_id,
                    tenant_id=tenant.id,
                    customer_id=preliminary.customer_id,
                    verification_id=preliminary.verification_id,
                )
                .first()
            )
            session = (
                Session.objects.select_for_update()
                .filter(
                    id=preliminary.id,
                    session_digest=session_digest,
                    tenant_id=tenant.id,
                    customer_id=preliminary.customer_id,
                    verification_id=preliminary.verification_id,
                    grant_id=preliminary.grant_id,
                )
                .first()
            )
            now = timezone.now()
            self._valid_verification(verification, tenant, now)
            assert verification is not None
            if (
                grant is None
                or grant.status != "CONSUMED"
                or grant.revoked_at is not None
                or grant.consumed_at is None
                or grant.issued_at < verification.verified_at
                or grant.expires_at > verification.expires_at
                or grant.consumed_at > now
                or session is None
                or session.revoked_at is not None
                or not session.created_at <= now < session.expires_at
                or session.expires_at > verification.expires_at
                or session.created_at < grant.consumed_at
            ):
                raise ConsumerAccessError()
            yield ConsumerContext(self._principal(session), credential)

    def resolve(self, credential: str) -> ConsumerContext:
        with self.authenticated(credential) as context:
            return context

    def revoke(self, tenant_id: UUID, resource_id: UUID, kind: str) -> None:
        if kind not in ("grant", "verification"):
            raise ConsumerAccessError()
        self.authority.authorize(tenant_id, resource_id, kind)
        self._revoke(tenant_id, resource_id, kind)

    def cancel_delivery(self, token: str) -> None:
        grant = Grant.objects.filter(token_digest=digest(token, "cg")).first()
        if grant is None:
            raise ConsumerAccessError()
        # Delivery failure is a security revocation, committed even if audit is down.
        with transaction.atomic():
            self._parents(grant.tenant_id, grant.customer_id)
            Verification.objects.select_for_update().get(id=grant.verification_id)
            locked = Grant.objects.select_for_update().get(id=grant.id)
            if locked.status != "REVOKED":
                locked.status, locked.revoked_at = "REVOKED", timezone.now()
                locked.save(update_fields=["status", "revoked_at"])
        record(
            "consumer.grant.revoke",
            actor_kind=AuditActorKind.SYSTEM,
            tenant_id=grant.tenant_id,
            resource_id=grant.id,
            result="success",
            security_revocation=True,
        )

    def _revoke(self, tenant_id: UUID, resource_id: UUID, kind: str) -> None:
        model = Grant if kind == "grant" else Verification
        preliminary = model.objects.filter(id=resource_id, tenant_id=tenant_id).first()
        if preliminary is None:
            raise ConsumerAccessError()
        with transaction.atomic():
            self._parents(tenant_id, preliminary.customer_id)
            verification_id = (
                preliminary.verification_id if isinstance(preliminary, Grant) else preliminary.id
            )
            Verification.objects.select_for_update().get(
                id=verification_id, tenant_id=tenant_id, customer_id=preliminary.customer_id
            )
            row = model.objects.select_for_update().get(
                id=resource_id, tenant_id=tenant_id, customer_id=preliminary.customer_id
            )
            if row.status != "REVOKED":
                row.status, row.revoked_at = "REVOKED", timezone.now()
                row.save(update_fields=["status", "revoked_at"])
                record(
                    f"consumer.{kind}.revoke",
                    actor_kind=AuditActorKind.SYSTEM,
                    tenant_id=tenant_id,
                    resource_id=resource_id,
                    mandatory=True,
                )

    def logout(self, credential: str) -> None:
        try:
            session_digest = digest(credential, "cs")
        except ConsumerAccessError:
            return
        preliminary = Session.objects.filter(session_digest=session_digest).first()
        if preliminary is None:
            return
        with transaction.atomic():
            self._parents(preliminary.tenant_id, preliminary.customer_id)
            Verification.objects.select_for_update().get(id=preliminary.verification_id)
            Grant.objects.select_for_update().get(id=preliminary.grant_id)
            session = Session.objects.select_for_update().get(id=preliminary.id)
            if session.revoked_at is None:
                session.revoked_at = timezone.now()
                session.save(update_fields=["revoked_at"])
        # Security revocation commits independently from best-effort logout audit.
        record(
            "consumer.session.logout",
            actor_kind=AuditActorKind.SYSTEM,
            tenant_id=preliminary.tenant_id,
            resource_id=preliminary.id,
        )
