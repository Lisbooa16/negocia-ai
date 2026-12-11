from datetime import timedelta
from unittest.mock import Mock

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from modules.debts.domain.exceptions import FinancialStateUnavailableError
from modules.debts.infrastructure.django.models import Debt, DebtBalanceVersion
from modules.policy.domain.policy_candidate import CandidateSearchStatus
from modules.policy.infrastructure.repositories.django_policy_candidate_repository import (
    DjangoPolicyCandidateRepository,
)
from modules.tenancy.infrastructure.django.models import Creditor

from .candidate_helpers import NOW, apply_balance_update, policy, scenario
from .test_candidates import balance_command, find

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("field", ["debt_updated_at", "snapshot_occurred_at"])
@pytest.mark.parametrize("delta", [-1, 0, 1])
@pytest.mark.parametrize("outcome", ["found", "absent", "ineligible"])
def test_financial_clock_boundary_precedes_all_normal_outcomes(world, field, delta, outcome):
    s = scenario(world)
    if outcome != "absent":
        policy(s)
    if outcome == "ineligible":
        Creditor.objects.filter(pk=s.creditor.id).update(status="INACTIVE")
    timestamp = NOW + timedelta(microseconds=delta)
    if field == "debt_updated_at":
        Debt.objects.filter(pk=s.debt.id).update(updated_at=timestamp)
    else:
        DebtBalanceVersion.objects.filter(debt_id=s.debt.id).update(occurred_at=timestamp)
    clock = Mock(return_value=NOW)
    s.repo = DjangoPolicyCandidateRepository(clock)
    if delta > 0:
        with CaptureQueriesContext(connection) as queries:
            with pytest.raises(
                FinancialStateUnavailableError, match=r"^Inconsistent financial evaluation clock$"
            ):
                find(s)
        assert not any('FROM "policy_negotiationpolicy"' in row["sql"] for row in queries)
    else:
        expected = {
            "found": CandidateSearchStatus.FOUND,
            "absent": CandidateSearchStatus.NO_APPLICABLE_POLICY,
            "ineligible": CandidateSearchStatus.DEBT_NOT_ELIGIBLE,
        }[outcome]
        assert find(s).status == expected
    clock.assert_called_once_with()


@pytest.mark.parametrize("regression", [False, True])
def test_latest_financial_update_cannot_be_used_before_its_timestamp(world, regression):
    s = scenario(world)
    policy(s)
    update = apply_balance_update(s, balance_command())
    timestamp = update.snapshot.occurred_at
    s.repo = DjangoPolicyCandidateRepository(
        lambda: timestamp - timedelta(microseconds=1) if regression else timestamp
    )
    if regression:
        with pytest.raises(FinancialStateUnavailableError, match="financial evaluation clock"):
            find(s)
    else:
        result = find(s)
        assert result.context.balance_version == 2
        assert result.context.as_of == timestamp
