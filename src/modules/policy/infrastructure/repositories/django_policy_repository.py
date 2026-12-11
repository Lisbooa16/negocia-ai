from collections.abc import Callable
from dataclasses import asdict, fields, replace
from datetime import UTC, datetime
from uuid import UUID, uuid4

from django.db import IntegrityError
from django.db.models import F, OuterRef, Q, Subquery, Window
from django.db.models.functions import Lag

from modules.debts.domain.exceptions import PortfolioNotFoundError
from modules.debts.infrastructure.django.models import Portfolio
from modules.identity.infrastructure.security.audit import security_event
from modules.identity.infrastructure.security.authorized_operation import authorized_operation
from modules.policy.application.ports.policy_repository import PolicyFilters, PolicyPage
from modules.policy.application.use_cases.list_policies import validate_page
from modules.policy.application.version_commands import (
    CreateVersionCommand,
    PublicationResult,
    VersionFilters,
    VersionPage,
)
from modules.policy.domain.exceptions import (
    DuplicatePolicyError,
    InvalidPolicyError,
    PolicyNotFoundError,
    PolicyRelationshipError,
    PolicyStateUnavailableError,
    PolicyVersionConflictError,
)
from modules.policy.domain.policy import NegotiationPolicy
from modules.policy.domain.policy_terms import PolicyTerms
from modules.policy.domain.policy_version import (
    NegotiationPolicyVersion,
    PolicyAggregate,
    PolicyVersionStatus,
)
from modules.policy.domain.selection_criteria import SelectionCriteria
from modules.policy.domain.validation import identity, utc
from modules.policy.domain.version_lifecycle import next_version, publish
from modules.policy.infrastructure.django import models
from modules.shared.domain.currency import Currency
from modules.tenancy.application.tenant_context import TenantContext, require_context
from modules.tenancy.domain.exceptions import CreditorNotFoundError, TenantScopeViolationError
from modules.tenancy.infrastructure.django.models import Creditor
from modules.tenancy.infrastructure.repositories.integrity import is_unique_violation


def _policy_entity(row):
    return NegotiationPolicy(
        **{field.name: getattr(row, field.name) for field in fields(NegotiationPolicy)}
    )


def _version_entity(row):
    terms = {field.name: getattr(row, field.name) for field in fields(PolicyTerms)}
    terms["currency"] = Currency(row.currency)
    return NegotiationPolicyVersion(
        row.id,
        row.tenant_id,
        row.policy_id,
        row.version,
        PolicyVersionStatus(row.status),
        PolicyTerms(**terms),
        SelectionCriteria(
            **{field.name: getattr(row, field.name) for field in fields(SelectionCriteria)}
        ),
        row.priority,
        row.effective_from,
        row.effective_until,
        row.created_by_id,
        row.created_at,
        row.published_at,
    )


def policy_entity(row):
    try:
        return _policy_entity(row)
    except (InvalidPolicyError, ValueError, TypeError):
        raise PolicyStateUnavailableError("Policy history unavailable") from None


def version_entity(row):
    try:
        return _version_entity(row)
    except (InvalidPolicyError, ValueError, TypeError):
        raise PolicyStateUnavailableError("Policy history unavailable") from None


def validated_version(policy, row):
    version = version_entity(row)
    try:
        PolicyAggregate(policy, version)
    except InvalidPolicyError:
        raise PolicyStateUnavailableError("Policy history unavailable") from None
    return version


def scope(context):
    require_context(context)
    latest = (
        models.NegotiationPolicyVersion.objects.filter(
            tenant_id=context.tenant_id, policy_id=OuterRef("pk")
        )
        .order_by("-version")
        .values("id")[:1]
    )
    return models.NegotiationPolicy.objects.filter(tenant_id=context.tenant_id).annotate(
        latest_version_id=Subquery(latest)
    )


def aggregates(context, rows):
    versions = {
        row.id: row
        for row in models.NegotiationPolicyVersion.objects.filter(
            tenant_id=context.tenant_id, pk__in=[row.latest_version_id for row in rows]
        )
    }
    result = []
    for row in rows:
        version = versions.get(row.latest_version_id)
        if version is None:
            raise PolicyStateUnavailableError("Policy history unavailable")
        policy = policy_entity(row)
        result.append(PolicyAggregate(policy, validated_version(policy, version)))
    return tuple(result)


def actor(context):
    require_context(context)
    if context.actor_id is None:
        raise InvalidPolicyError("Administrative actor required")
    return context.actor_id


class DjangoPolicyRepository:
    """Explicit lifecycle operations; Tenant-first locks and mandatory transactional audit."""

    def __init__(self, clock: Callable[[], datetime] | None = None) -> None:
        self.clock = clock or (lambda: datetime.now(UTC))

    def _locked_policy(self, context, policy_id):
        identity(policy_id)
        preliminary = models.NegotiationPolicy.objects.filter(
            tenant_id=context.tenant_id, pk=policy_id
        ).first()
        if preliminary is None:
            raise PolicyNotFoundError("Policy not found")
        creditor = (
            Creditor.objects.select_for_update()
            .filter(tenant_id=context.tenant_id, pk=preliminary.creditor_id)
            .first()
        )
        portfolio = None
        if preliminary.portfolio_id is not None:
            portfolio = (
                Portfolio.objects.select_for_update()
                .filter(tenant_id=context.tenant_id, pk=preliminary.portfolio_id)
                .first()
            )
        row = models.NegotiationPolicy.objects.select_for_update().get(
            tenant_id=context.tenant_id, pk=policy_id
        )
        if (
            creditor is None
            or row.creditor_id != preliminary.creditor_id
            or row.portfolio_id != preliminary.portfolio_id
            or (
                row.portfolio_id is not None
                and (portfolio is None or portfolio.creditor_id != row.creditor_id)
            )
        ):
            raise PolicyStateUnavailableError("Policy relationships unavailable")
        policy = policy_entity(row)
        versions = self._versions(context, policy_id)
        latest = versions.order_by("-version").first()
        if latest is None:
            raise PolicyStateUnavailableError("Policy history unavailable")
        validated_version(policy, latest)
        self._validate_history(context, policy)
        return row, policy, creditor, portfolio, latest

    @staticmethod
    def _versions(context, policy_id):
        return models.NegotiationPolicyVersion.objects.filter(
            tenant_id=context.tenant_id, policy_id=policy_id
        )

    @staticmethod
    def _active_chain(creditor, portfolio):
        if creditor.status != "ACTIVE" or (portfolio is not None and portfolio.status != "ACTIVE"):
            raise PolicyRelationshipError("Resources incompatible or inactive")

    def _now(self, policy, latest):
        now = self.clock()
        try:
            utc(now)
        except InvalidPolicyError:
            raise PolicyStateUnavailableError("Inconsistent policy clock") from None
        if now < policy.updated_at or now < latest.created_at:
            raise PolicyStateUnavailableError("Inconsistent policy clock")
        return now

    @staticmethod
    def _event(context, action, target):
        security_event(
            action,
            actor_id=actor(context),
            tenant_id=context.tenant_id,
            resource_id=target,
            mandatory=True,
        )

    def create_version(
        self,
        context: TenantContext,
        policy_id: UUID,
        command: CreateVersionCommand,
    ) -> NegotiationPolicyVersion:
        actor_id = actor(context)
        command.__post_init__()
        with authorized_operation(
            actor_id, str(context.tenant_id), "policy:version:create", write=True
        ):
            row, policy, creditor, portfolio, latest = self._locked_policy(context, policy_id)
            self._active_chain(creditor, portfolio)
            number = next_version(latest.version, command.expected_latest_version)
            now = self._now(policy, latest)
            version = NegotiationPolicyVersion(
                uuid4(),
                context.tenant_id,
                policy_id,
                number,
                PolicyVersionStatus.DRAFT,
                command.terms,
                command.criteria,
                command.priority,
                command.effective_from,
                command.effective_until,
                actor_id,
                now,
            )
            models.NegotiationPolicyVersion.objects.create(
                id=version.id,
                tenant_id=context.tenant_id,
                policy_id=policy_id,
                version=number,
                status="DRAFT",
                **asdict(command.terms),
                **asdict(command.criteria),
                priority=command.priority,
                effective_from=command.effective_from,
                effective_until=command.effective_until,
                created_by_id=actor_id,
                created_at=now,
                published_at=None,
            )
            row.updated_at = now
            row.save(update_fields=["updated_at"])
            self._event(context, "policy.version.create", version.id)
        return version

    def publish_version(
        self,
        context: TenantContext,
        policy_id: UUID,
        version_id: UUID,
    ) -> PublicationResult:
        actor_id = actor(context)
        identity(version_id)
        with authorized_operation(
            actor_id, str(context.tenant_id), "policy:version:publish", write=True
        ):
            row, policy, creditor, portfolio, latest = self._locked_policy(context, policy_id)
            selected = (
                self._versions(context, policy_id).select_for_update().filter(pk=version_id).first()
            )
            if selected is None:
                raise PolicyNotFoundError("Policy version not found")
            version = validated_version(policy, selected)
            if version.status == PolicyVersionStatus.PUBLISHED:
                return PublicationResult(True, version)
            if version.version != latest.version:
                raise PolicyVersionConflictError("draft_superseded")
            if not policy.enabled:
                raise PolicyVersionConflictError("policy_disabled")
            self._active_chain(creditor, portfolio)
            previous = (
                self._versions(context, policy_id)
                .filter(status="PUBLISHED")
                .order_by("-effective_from")
                .first()
            )
            previous_start = None
            if previous is not None:
                previous_start = validated_version(policy, previous).effective_from
            now = self._now(policy, latest)
            published = publish(version, latest.version, now, previous_start)
            selected.status = published.status
            selected.published_at = published.published_at
            selected.effective_from = published.effective_from
            selected.save(update_fields=["status", "published_at", "effective_from"])
            row.updated_at = now
            row.save(update_fields=["updated_at"])
            self._event(context, "policy.version.publish", version.id)
        return PublicationResult(False, published)

    def change_status(
        self,
        context: TenantContext,
        policy_id: UUID,
        enabled: bool,
    ) -> PolicyAggregate:
        actor_id = actor(context)
        if type(enabled) is not bool:
            raise InvalidPolicyError("Boolean required")
        with authorized_operation(actor_id, str(context.tenant_id), "policy:manage", write=True):
            row, policy, creditor, portfolio, latest = self._locked_policy(context, policy_id)
            if policy.enabled == enabled:
                return PolicyAggregate(policy, validated_version(policy, latest))
            if enabled:
                self._active_chain(creditor, portfolio)
            now = self._now(policy, latest)
            row.enabled, row.updated_at = enabled, now
            row.save(update_fields=["enabled", "updated_at"])
            self._event(context, "policy.status.change", policy.id)
            result = PolicyAggregate(
                replace(policy, enabled=enabled, updated_at=now), validated_version(policy, latest)
            )
        return result

    def list_versions(
        self,
        context: TenantContext,
        policy_id: UUID,
        filters: VersionFilters,
        offset: int,
        limit: int,
    ) -> VersionPage:
        actor_id = actor(context)
        identity(policy_id)
        filters.__post_init__()
        validate_page(offset, limit)
        with authorized_operation(
            actor_id, str(context.tenant_id), "policy:version:read", write=True
        ):
            policy = self._read_policy(context, policy_id)
            rows = self._versions(context, policy_id).order_by("-version")
            if filters.status is not None:
                rows = rows.filter(status=filters.status)
            count = rows.count()
            result = tuple(validated_version(policy, row) for row in rows[offset : offset + limit])
            return VersionPage(result, count, offset, limit)

    def _validate_history(self, context, policy):
        # Cross-row metadata checks remain in SQL; never hydrate an unbounded history.
        rows = self._versions(context, policy.id)
        chronology = rows.annotate(
            previous_created=Window(Lag("created_at"), order_by=F("version").asc())
        )
        if chronology.filter(
            Q(created_at__lt=policy.created_at) | Q(created_at__lt=F("previous_created"))
        ).exists():
            raise PolicyStateUnavailableError("Policy history unavailable")
        publications = rows.filter(status="PUBLISHED").annotate(
            previous_start=Window(Lag("effective_from"), order_by=F("version").asc()),
            previous_publication=Window(Lag("published_at"), order_by=F("version").asc()),
        )
        if publications.filter(
            Q(effective_from__lte=F("previous_start"))
            | Q(published_at__lt=F("previous_publication"))
            | Q(published_at__gt=policy.updated_at)
        ).exists():
            raise PolicyStateUnavailableError("Policy history unavailable")

    def _read_policy(self, context, policy_id):
        # Callers retain authorized_operation's Tenant-first locks through history
        # validation AND version selection. Under READ COMMITTED, atomic() alone
        # would allow a publisher/status writer to commit between these queries.
        rows = list(scope(context).filter(pk=policy_id))
        if not rows:
            raise PolicyNotFoundError("Policy not found")
        policy = aggregates(context, rows)[0].policy
        self._validate_history(context, policy)
        return policy

    def get_version(
        self,
        context: TenantContext,
        policy_id: UUID,
        version_id: UUID,
    ) -> NegotiationPolicyVersion:
        actor_id = actor(context)
        identity(policy_id)
        identity(version_id)
        with authorized_operation(
            actor_id, str(context.tenant_id), "policy:version:read", write=True
        ):
            policy = self._read_policy(context, policy_id)
            row = self._versions(context, policy_id).filter(pk=version_id).first()
            if row is None:
                raise PolicyNotFoundError("Policy version not found")
            return validated_version(policy, row)

    def get_effective_version(
        self,
        context: TenantContext,
        policy_id: UUID,
        as_of: datetime,
    ) -> NegotiationPolicyVersion | None:
        """Internal temporal lookup, one SQL candidate; not debt eligibility or global selection."""
        actor_id = actor(context)
        identity(policy_id)
        utc(as_of)
        with authorized_operation(
            actor_id, str(context.tenant_id), "policy:version:read", write=True
        ):
            policy = self._read_policy(context, policy_id)
            row = (
                self._versions(context, policy_id)
                .filter(
                    status="PUBLISHED",
                    effective_from__lte=as_of,
                )
                .order_by("-effective_from")
                .first()
            )
            if row is None:
                return None
            version = validated_version(policy, row)
            if not policy.enabled or (
                version.effective_until is not None and as_of >= version.effective_until
            ):
                return None
            return version

    def create_with_initial_version(
        self,
        context: TenantContext,
        policy: NegotiationPolicy,
        version: NegotiationPolicyVersion,
    ) -> PolicyAggregate:
        actor_id = actor(context)
        aggregate = PolicyAggregate(policy, version)
        if policy.tenant_id != context.tenant_id or version.created_by != actor_id:
            raise TenantScopeViolationError("Resource outside authorized context")
        if (
            not policy.enabled
            or version.version != 1
            or version.status != PolicyVersionStatus.DRAFT
            or version.published_at is not None
        ):
            raise InvalidPolicyError("Initial draft required")
        try:
            with authorized_operation(
                actor_id, str(context.tenant_id), "policy:create", write=True
            ):
                try:
                    creditor = Creditor.objects.select_for_update().get(
                        pk=policy.creditor_id,
                        tenant_id=context.tenant_id,
                    )
                except Creditor.DoesNotExist:
                    raise CreditorNotFoundError("Creditor not found") from None
                portfolio = None
                if policy.portfolio_id is not None:
                    try:
                        portfolio = Portfolio.objects.select_for_update().get(
                            pk=policy.portfolio_id,
                            tenant_id=context.tenant_id,
                        )
                    except Portfolio.DoesNotExist:
                        raise PortfolioNotFoundError("Portfolio not found") from None
                if creditor.status != "ACTIVE" or (
                    portfolio is not None
                    and (
                        portfolio.status != "ACTIVE" or portfolio.creditor_id != policy.creditor_id
                    )
                ):
                    raise PolicyRelationshipError("Resources incompatible or inactive")
                models.NegotiationPolicy.objects.create(**asdict(policy))
                models.NegotiationPolicyVersion.objects.create(
                    id=version.id,
                    tenant_id=context.tenant_id,
                    policy_id=policy.id,
                    version=1,
                    status="DRAFT",
                    **asdict(version.terms),
                    **asdict(version.criteria),
                    priority=version.priority,
                    effective_from=version.effective_from,
                    effective_until=version.effective_until,
                    created_by_id=actor_id,
                    created_at=version.created_at,
                    published_at=None,
                )
                security_event(
                    "policy.create",
                    actor_id=actor_id,
                    tenant_id=context.tenant_id,
                    resource_id=policy.id,
                    mandatory=True,
                )
        except IntegrityError as exc:
            if is_unique_violation(
                exc,
                "policy_reference_unique",
                "policy_negotiationpolicy.tenant_id, policy_negotiationpolicy.creditor_id, policy_negotiationpolicy.external_reference",
            ):
                raise DuplicatePolicyError("Policy already exists for creditor") from None
            raise
        return aggregate

    def get_by_id(self, context: TenantContext, policy_id: UUID) -> PolicyAggregate:
        actor_id = actor(context)
        identity(policy_id)
        with authorized_operation(actor_id, str(context.tenant_id), "policy:read", write=False):
            rows = list(scope(context).filter(pk=policy_id))
            if not rows:
                raise PolicyNotFoundError("Policy not found")
            return aggregates(context, rows)[0]

    def list_page(
        self,
        context: TenantContext,
        filters: PolicyFilters,
        offset: int,
        limit: int,
    ) -> PolicyPage:
        actor_id = actor(context)
        filters.__post_init__()
        validate_page(offset, limit)
        with authorized_operation(actor_id, str(context.tenant_id), "policy:list", write=False):
            rows = scope(context).order_by("created_at", "id")
            for name in ("creditor_id", "portfolio_id", "enabled"):
                value = getattr(filters, name)
                if value is not None:
                    rows = rows.filter(**{name: value})
            count = rows.count()
            return PolicyPage(
                aggregates(context, list(rows[offset : offset + limit])), count, offset, limit
            )
