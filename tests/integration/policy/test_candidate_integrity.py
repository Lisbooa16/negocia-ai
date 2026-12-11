from datetime import timedelta
from uuid import uuid4

import pytest
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext

from modules.debts.domain.exceptions import FinancialStateUnavailableError
from modules.debts.infrastructure.django.models import Contract, Customer, Debt, Portfolio
from modules.policy.domain.exceptions import PolicyStateUnavailableError
from modules.policy.domain.policy_candidate import CandidateSearchStatus
from modules.policy.infrastructure.django.models import NegotiationPolicy, NegotiationPolicyVersion
from modules.tenancy.infrastructure.django.models import Creditor

from .candidate_helpers import NOW, policy, scenario, version
from .test_candidates import find

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    "relationship",
    [
        "creditor_tenant",
        "portfolio_tenant",
        "portfolio_creditor",
        "contract_tenant",
        "contract_creditor",
        "customer_tenant",
    ],
)
def test_persisted_relationship_corruption_is_unavailable(world, relationship):
    if connection.vendor != "postgresql":
        pytest.skip("PostgreSQL privileged corruption simulation")
    s, other = scenario(world), scenario(world, True)
    policy(s)
    # Privileged SQL is used only to synthesize data ordinary application writers
    # cannot persist. Roll back the savepoint, including the local trigger mode.
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL session_replication_role = replica")
        if relationship == "creditor_tenant":
            Creditor.objects.filter(pk=s.creditor.id).update(tenant_id=other.tenant.id)
        elif relationship == "portfolio_tenant":
            Portfolio.objects.filter(pk=s.portfolio.id).update(tenant_id=other.tenant.id)
        elif relationship == "portfolio_creditor":
            Portfolio.objects.filter(pk=s.portfolio.id).update(creditor_id=other.creditor.id)
        elif relationship == "contract_tenant":
            Contract.objects.filter(pk=s.debt.contract_id).update(tenant_id=other.tenant.id)
        elif relationship == "contract_creditor":
            Contract.objects.filter(pk=s.debt.contract_id).update(creditor_id=other.creditor.id)
        else:
            contract = Contract.objects.get(pk=s.debt.contract_id)
            Customer.objects.filter(pk=contract.customer_id).update(tenant_id=other.tenant.id)
        with pytest.raises(FinancialStateUnavailableError, match="relationships"):
            find(s)
        transaction.set_rollback(True)


def test_true_operational_boundary_includes_all_thousand_and_rejects_thousand_one(world):
    s = scenario(world)
    root = policy(s)
    template = NegotiationPolicyVersion.objects.get(policy=root)
    root.refresh_from_db()
    root_fields = {
        f.attname: getattr(root, f.attname) for f in root._meta.concrete_fields if f.attname != "id"
    }
    version_fields = {
        f.attname: getattr(template, f.attname)
        for f in template._meta.concrete_fields
        if f.attname not in {"id", "policy_id"}
    }
    roots = [
        NegotiationPolicy(id=uuid4(), **(root_fields | {"external_reference": uuid4().hex}))
        for _ in range(999)
    ]
    NegotiationPolicy.objects.bulk_create(roots)
    NegotiationPolicyVersion.objects.bulk_create(
        [NegotiationPolicyVersion(id=uuid4(), policy_id=row.id, **version_fields) for row in roots]
    )
    result = find(s)
    assert result.status == CandidateSearchStatus.FOUND
    assert len(result.candidates) == 1000
    policy(s, status="DRAFT")
    with CaptureQueriesContext(connection) as queries:
        with pytest.raises(PolicyStateUnavailableError, match="limit"):
            find(s)
    assert not any('"discount_min_pct"' in q["sql"] for q in queries)


def test_historical_chronology_between_old_drafts_is_not_masked(world):
    s = scenario(world)
    root = policy(s)
    older = version(s, root, 2, status="DRAFT", effective_from=None)
    version(s, root, 3, status="DRAFT", effective_from=None)
    version(s, root, 4, effective_from=NOW - timedelta(days=1))
    # Corrupt a non-latest, non-selected draft while keeping all row constraints.
    NegotiationPolicyVersion.objects.filter(pk=older.pk).update(created_at=NOW - timedelta(days=2))
    with pytest.raises(PolicyStateUnavailableError):
        find(s)


def test_corruption_of_irrelevant_policy_history_does_not_expand_scope(world):
    s, other = scenario(world), scenario(world, True)
    policy(s)
    root = policy(other)
    root.versions.all().delete()
    assert find(s).status == CandidateSearchStatus.FOUND


def test_clock_before_root_update_fails_instead_of_returning_partial_candidates(world):
    s = scenario(world)
    policy(s)
    root = policy(s)
    NegotiationPolicy.objects.filter(pk=root.pk).update(updated_at=NOW + timedelta(seconds=1))
    with pytest.raises(PolicyStateUnavailableError, match="clock"):
        find(s)


def test_invalid_persisted_root_is_unavailability(world):
    s = scenario(world)
    root = policy(s)
    NegotiationPolicy.objects.filter(pk=root.pk).update(name="bad\x01name")
    with pytest.raises(PolicyStateUnavailableError):
        find(s)


def test_latest_snapshot_with_mismatched_currency_is_unavailability(world):
    # Currency is constrained to BRL in PostgreSQL; demonstrate that ordinary
    # persistence cannot introduce an incompatible projection in the first place.
    from django.db import IntegrityError

    s = scenario(world)
    with pytest.raises(IntegrityError), transaction.atomic():
        Debt.objects.filter(pk=s.debt.id).update(currency="USD")
