from uuid import uuid4

import pytest

from modules.negotiation.interfaces.api.serializers import CounterRequest, RefreshRequest


@pytest.mark.parametrize("field", ["monthly_budget", "down_payment_budget"])
@pytest.mark.parametrize(
    "value", [1, 1.5, True, None, [], {}, "1e2", "NaN", "Infinity", "1.001", "1" * 1000, " 1.00 "]
)
def test_money_json_values_are_strings_with_bounded_exact_scale(field, value):
    payload = {
        "expected_session_version": 1,
        "expected_offer_revision": str(uuid4()),
        "monthly_budget": "10.00",
        "down_payment_budget": "0",
    }
    payload[field] = value
    serializer = CounterRequest(data=payload)
    assert not serializer.is_valid()
    assert field in serializer.errors


@pytest.mark.parametrize("serializer_type", [CounterRequest, RefreshRequest])
def test_revision_uuid_does_not_accept_json_integer(serializer_type):
    serializer = serializer_type(
        data={
            "expected_session_version": 1,
            "expected_offer_revision": 0,
            "monthly_budget": "10",
            "down_payment_budget": "0",
        }
    )
    assert not serializer.is_valid()
    assert "expected_offer_revision" in serializer.errors
