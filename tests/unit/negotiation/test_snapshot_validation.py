from copy import deepcopy
from decimal import Decimal

import pytest

from modules.negotiation.domain.offers import initial_alternatives
from modules.negotiation.domain.session import NegotiationError
from modules.negotiation.infrastructure.snapshots import dump, load
from tests.unit.negotiation.helpers import resolution


@pytest.mark.parametrize(
    "payload",
    [
        None,
        [],
        {},
        {"schema": True, "financial": {}},
        {"schema": 2, "financial": {}},
        {"schema": 1, "financial": {"type": "__import__", "fields": {}}},
        {"schema": 1, "financial": {"type": "Money", "fields": {}}},
        {"schema": 1, "financial": {"type": "Decimal", "value": "1e9999999"}},
        {"schema": 1, "financial": {"type": "tuple", "value": [None] * 26}},
        {
            "schema": 1,
            "financial": {"type": "Money", "fields": {"amount": 0, "currency": "BRL", "extra": 0}},
        },
    ],
)
def test_snapshot_rejects_untrusted_shapes(payload):
    with pytest.raises(NegotiationError, match="offer_state_unavailable"):
        load(payload)


@pytest.mark.parametrize(
    "pct,exact,payable,adjustment",
    [("91.37", "1.25998", "1.26", "0.00002"), ("91.41", "1.25414", "1.25", "-0.00414")],
)
def test_snapshot_roundtrip_preserves_signed_adjustment(pct, exact, payable, adjustment):
    source = resolution("14.60", discount_initial_pct=Decimal(pct))
    option = initial_alternatives(source).options[0]
    restored = load(dump(option))
    assert restored.plan.exact_total.amount == Decimal(exact)
    assert restored.plan.total.amount == Decimal(payable)
    assert restored.plan.conversion_adjustment == Decimal(adjustment)


def test_snapshot_financial_tampering_is_rejected():
    snapshot = deepcopy(dump(initial_alternatives(resolution()).options[0]))
    snapshot["financial"]["fields"]["plan"]["fields"]["conversion"]["fields"]["adjustment"][
        "value"
    ] = "0.000001"
    with pytest.raises(NegotiationError, match="offer_state_unavailable"):
        load(snapshot)
