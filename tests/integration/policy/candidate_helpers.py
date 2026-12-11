from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

from modules.policy.domain.selection_criteria import SelectionCriteria
from modules.policy.infrastructure.django.models import NegotiationPolicy, NegotiationPolicyVersion
from modules.policy.infrastructure.repositories.django_policy_candidate_repository import (
    DjangoPolicyCandidateRepository,
)
from modules.tenancy.application.tenant_context import TenantContext
from tests.integration.debts.financial_helpers import create_debt, setup
from tests.unit.policy.helpers import terms

NOW = datetime(2026, 12, 11, 3, tzinfo=UTC)
START = NOW - timedelta(days=20)


def scenario(world, tenant_b=False):
    a, b, users = world
    tenant, actor = (b, users["mb"]) if tenant_b else (a, users["ma"])
    parent, _customer, grouping, contract = setup(tenant, actor)
    debt = create_debt(tenant, contract, grouping, actor)
    return SimpleNamespace(
        tenant=tenant,
        actor=actor,
        users=users,
        creditor=parent,
        portfolio=grouping,
        debt=debt,
        context=TenantContext(tenant.id, actor.pk),
        repo=DjangoPolicyCandidateRepository(lambda: NOW),
    )


def policy(
    s,
    *,
    specific=False,
    enabled=True,
    criteria=None,
    status="PUBLISHED",
    effective_from=START,
    effective_until=None,
    priority=100,
):
    root = NegotiationPolicy.objects.create(
        id=uuid4(),
        tenant_id=s.tenant.id,
        creditor_id=s.creditor.id,
        portfolio_id=s.portfolio.id if specific else None,
        external_reference=uuid4().hex,
        name="Synthetic",
        enabled=enabled,
        created_at=START,
        updated_at=START,
    )
    version(
        s,
        root,
        1,
        criteria=criteria,
        status=status,
        effective_from=effective_from,
        effective_until=effective_until,
        priority=priority,
    )
    return root


def version(
    s,
    root,
    number,
    *,
    criteria=None,
    status="PUBLISHED",
    effective_from=START,
    effective_until=None,
    priority=100,
):
    created = START + timedelta(seconds=number)
    # Publication is never retroactive; initial publication starts after creation.
    published = max(created, effective_from or created)
    if status == "PUBLISHED":
        effective_from = published
    row = NegotiationPolicyVersion.objects.create(
        id=uuid4(),
        tenant_id=s.tenant.id,
        policy_id=root.id,
        version=number,
        status=status,
        **asdict(terms()),
        **asdict(criteria or SelectionCriteria()),
        priority=priority,
        effective_from=effective_from,
        effective_until=effective_until,
        created_by_id=s.actor.pk,
        created_at=created,
        published_at=published if status == "PUBLISHED" else None,
    )
    NegotiationPolicy.objects.filter(pk=root.pk).update(
        updated_at=max(published, NegotiationPolicy.objects.get(pk=root.pk).updated_at)
    )
    return row
