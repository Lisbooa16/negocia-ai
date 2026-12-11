"""Shared SQL selection core. Caller must hold authorized Tenant-first locks.

This module accepts only a scope, never fabricates a staff or consumer identity.
"""

from django.db.models import OuterRef, Q, Subquery

from modules.policy.domain.exceptions import PolicyStateUnavailableError
from modules.policy.domain.policy_candidate import CandidateSearchStatus, PolicyCandidateSet
from modules.policy.domain.policy_matching import match_policy
from modules.policy.infrastructure.django.models import NegotiationPolicyVersion
from modules.policy.infrastructure.repositories.django_policy_repository import (
    policy_entity,
    tenant_policy_scope,
    validated_version,
)
from modules.policy.infrastructure.repositories.policy_history import validate_tenant_histories

MAX_POLICIES_PER_EVALUATION = 1000


def select_policy_candidates(
    tenant_id,
    selection,
    *,
    roots_query=None,
    history_validator=None,
    limit=MAX_POLICIES_PER_EVALUATION,
):
    publication = NegotiationPolicyVersion.objects.filter(
        tenant_id=tenant_id,
        policy_id=OuterRef("pk"),
        status="PUBLISHED",
        effective_from__lte=selection.as_of,
    ).order_by("-effective_from")
    roots_query = tenant_policy_scope(tenant_id) if roots_query is None else roots_query
    roots = list(
        roots_query.filter(creditor_id=selection.creditor_id, enabled=True)
        .filter(Q(portfolio_id=selection.portfolio_id) | Q(portfolio_id__isnull=True))
        .annotate(publication_id=Subquery(publication.values("id")[:1]))
        .order_by("id")[: limit + 1]
    )
    if len(roots) > limit:
        raise PolicyStateUnavailableError("Policy evaluation limit exceeded")
    candidates = []
    if roots:
        policies = [policy_entity(row) for row in roots]
        if history_validator is None:
            validate_tenant_histories(tenant_id, policies)
        else:
            history_validator(policies)
        # Validate latest independently of the selected publication, including
        # policies with only drafts, futures, or an expired publication.
        ids = {row.latest_version_id for row in roots} | {row.publication_id for row in roots}
        versions = {
            row.id: row
            for row in NegotiationPolicyVersion.objects.filter(
                tenant_id=tenant_id, pk__in=ids - {None}
            )
        }
        for root, policy in zip(roots, policies, strict=True):
            latest = versions.get(root.latest_version_id)
            if latest is None:
                raise PolicyStateUnavailableError("Policy history unavailable")
            latest_entity = validated_version(policy, latest)
            if selection.as_of < max(policy.updated_at, latest_entity.created_at):
                raise PolicyStateUnavailableError("Inconsistent selection clock")
            if root.publication_id is None:
                continue
            selected = versions.get(root.publication_id)
            if selected is None:
                raise PolicyStateUnavailableError("Policy history unavailable")
            candidate = match_policy(policy, validated_version(policy, selected), selection)
            if candidate is not None:
                candidates.append(candidate)
    return PolicyCandidateSet(
        selection,
        tuple(candidates),
        CandidateSearchStatus.FOUND if candidates else CandidateSearchStatus.NO_APPLICABLE_POLICY,
    )
