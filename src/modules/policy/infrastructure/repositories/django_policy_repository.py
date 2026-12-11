from dataclasses import asdict, fields
from uuid import UUID

from django.db import IntegrityError
from django.db.models import OuterRef, Subquery

from modules.debts.domain.exceptions import PortfolioNotFoundError
from modules.debts.infrastructure.django.models import Portfolio
from modules.identity.infrastructure.security.audit import security_event
from modules.identity.infrastructure.security.authorized_operation import authorized_operation
from modules.policy.application.ports.policy_repository import PolicyFilters, PolicyPage
from modules.policy.application.use_cases.list_policies import validate_page
from modules.policy.domain.exceptions import (
    DuplicatePolicyError,
    InvalidPolicyError,
    PolicyNotFoundError,
    PolicyRelationshipError,
    PolicyStateUnavailableError,
)
from modules.policy.domain.policy import NegotiationPolicy
from modules.policy.domain.policy_terms import PolicyTerms
from modules.policy.domain.policy_version import (
    NegotiationPolicyVersion,
    PolicyAggregate,
    PolicyVersionStatus,
)
from modules.policy.domain.selection_criteria import SelectionCriteria
from modules.policy.domain.validation import identity
from modules.policy.infrastructure.django import models
from modules.shared.domain.currency import Currency
from modules.tenancy.application.tenant_context import TenantContext, require_context
from modules.tenancy.domain.exceptions import CreditorNotFoundError, TenantScopeViolationError
from modules.tenancy.infrastructure.django.models import Creditor
from modules.tenancy.infrastructure.repositories.integrity import is_unique_violation


def policy_entity(row):
    return NegotiationPolicy(
        **{field.name: getattr(row, field.name) for field in fields(NegotiationPolicy)}
    )


def version_entity(row):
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
        result.append(PolicyAggregate(policy_entity(row), version_entity(version)))
    return tuple(result)


def actor(context):
    require_context(context)
    if context.actor_id is None:
        raise InvalidPolicyError("Administrative actor required")
    return context.actor_id


class DjangoPolicyRepository:
    """No update/delete/publish port. Locks and audit share the business transaction."""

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
