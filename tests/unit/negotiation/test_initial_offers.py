from decimal import Decimal

import pytest

from modules.negotiation.domain.offers import initial_alternatives
from modules.negotiation.infrastructure.snapshots import dump, load
from tests.unit.negotiation.helpers import resolution


@pytest.mark.parametrize("count", [1, 2, 12, 24])
def test_initial_options_use_maximum_feasible_count(count):
    source = resolution(max_installments=count)
    result = initial_alternatives(source)
    assert result.options[0].plan.mode == "CASH"
    if count > 1:
        assert len(result.options[1].plan.installments) == count
    else:
        assert len(result.options) == 1


def test_subcentavo_snapshot_roundtrip():
    source = resolution("14.60", discount_initial_pct=Decimal("91.37"))
    option = initial_alternatives(source).options[0]
    assert option.plan.exact_total.amount == Decimal("1.25998")
    assert option.plan.total.amount == Decimal("1.26")
    assert option.plan.conversion_adjustment == Decimal("0.00002")
    assert load(dump(option)) == option
