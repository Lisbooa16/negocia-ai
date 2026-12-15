import json
from uuid import uuid4

import pytest
from django.conf import settings

from modules.payments.infrastructure.django.models import PaymentCharge
from tests.integration.payments.test_flow import arrange

pytestmark = pytest.mark.django_db(transaction=True)


def urls(aid, installment):
    return f"/api/v1/consumer/agreements/{aid}/installments/{installment.id}/charges/"


def test_charge_api_creation_replay_read_status_csrf(world, consumer_client, monkeypatch):
    _, actor, aid, installment, _, _, charges = arrange(world)
    monkeypatch.setattr("modules.payments.interfaces.api.views.DjangoCharges", lambda: charges)
    consumer_client.cookies[settings.CONSUMER_COOKIE_NAME] = actor.credential
    key = str(uuid4())
    url = urls(aid, installment)
    response = consumer_client.post(url, {}, format="json", HTTP_IDEMPOTENCY_KEY=key)
    assert response.status_code == 201, response.content
    assert "no-store" in response["Cache-Control"]
    cid = response.json()["id"]
    assert consumer_client.post(url, {}, format="json", HTTP_IDEMPOTENCY_KEY=key).status_code == 200
    assert consumer_client.get(f"/api/v1/consumer/payments/charges/{cid}/").status_code == 200
    status = consumer_client.get(f"/api/v1/consumer/agreements/{aid}/payment-status/")
    assert status.status_code == 200 and len(status.json()["installments"]) == 1
    assert (
        consumer_client.get(f"/api/v1/consumer/agreements/{uuid4()}/payment-status/").status_code
        == 404
    )
    assert consumer_client.get(f"/api/v1/consumer/payments/charges/{uuid4()}/").status_code == 404
    consumer_client.credentials()
    assert consumer_client.post(url, {}, format="json", HTTP_IDEMPOTENCY_KEY=key).status_code == 403


@pytest.mark.parametrize(
    "payload",
    [
        None,
        [],
        [{"amount": 1}],
        "string",
        1,
        1.5,
        True,
        {"amount": "1.00"},
        {"receiver": "untrusted"},
    ],
)
def test_charge_api_rejects_untrusted_payload(world, consumer_client, payload):
    _, actor, aid, installment, _, _, _ = arrange(world)
    consumer_client.cookies[settings.CONSUMER_COOKIE_NAME] = actor.credential
    response = consumer_client.post(
        urls(aid, installment),
        json.dumps(payload),
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY=str(uuid4()),
    )
    assert response.status_code == 400 and "no-store" in response["Cache-Control"]
    assert not PaymentCharge.objects.exists()


def test_emission_without_approved_policy_fails_closed(world, consumer_client):
    _, actor, aid, installment, _, _, _ = arrange(world)
    consumer_client.cookies[settings.CONSUMER_COOKIE_NAME] = actor.credential
    response = consumer_client.post(
        urls(aid, installment), {}, format="json", HTTP_IDEMPOTENCY_KEY=str(uuid4())
    )
    assert response.status_code == 503 and not PaymentCharge.objects.exists()


def test_api_pending_external_effect_is_202(world, consumer_client, monkeypatch):
    _, actor, aid, installment, _, _, charges = arrange(world, gateway_mode="timeout_after")
    monkeypatch.setattr("modules.payments.interfaces.api.views.DjangoCharges", lambda: charges)
    consumer_client.cookies[settings.CONSUMER_COOKIE_NAME] = actor.credential
    response = consumer_client.post(
        urls(aid, installment), {}, format="json", HTTP_IDEMPOTENCY_KEY=str(uuid4())
    )
    assert response.status_code == 202 and response.json()["pix_copy_paste"] == ""


def test_public_gate_and_unknown_webhook_fail_closed(world, client):
    _, actor, aid, _installment, _, _, _ = arrange(world)
    client.cookies[settings.CONSUMER_COOKIE_NAME] = actor.credential
    assert client.get(f"/api/v1/consumer/agreements/{aid}/payment-status/").status_code == 503
    response = client.post(
        "/api/v1/payments/webhooks/unknown/", "{}", content_type="application/json"
    )
    assert response.status_code == 503 and "no-store" in response["Cache-Control"]
    response = client.post(
        "/api/v1/payments/webhooks/unknown/", "x" * 65537, content_type="application/json"
    )
    assert response.status_code == 413
