import json
from uuid import UUID

import pytest
from django.conf import settings

from modules.agreements.infrastructure.django.models import (
    Agreement,
    AgreementCommand,
    AgreementEvent,
    Consent,
    Installment,
    OutboxEvent,
)
from modules.negotiation.infrastructure.django.models import NegotiationEvent, NegotiationSession
from tests.integration.agreements.test_formalization import setup

pytestmark = pytest.mark.django_db(transaction=True)


def payload(cmd):
    return {
        "expected_session_version": cmd.expected_session_version,
        "offer_revision_id": str(cmd.offer_revision_id),
        "offer_option_id": str(cmd.offer_option_id),
        "terms_schema_version": 1,
        "terms_hash": cmd.terms_hash,
        "accepted": True,
    }


def test_api_acceptance_receipt_replay_csrf(world, consumer_client):
    _repo, actor, cmd, *_ = setup(world)
    client = consumer_client
    client.cookies[settings.CONSUMER_COOKIE_NAME] = actor.credential
    url = f"/api/v1/consumer/negotiations/{cmd.session_id}/accept/"
    result = client.post(
        url, payload(cmd), format="json", HTTP_IDEMPOTENCY_KEY=str(cmd.idempotency_key)
    )
    assert result.status_code == 201, result.content
    assert "no-store" in result["Cache-Control"]
    agreement_id = UUID(result.json()["id"])
    receipt = client.get(f"/api/v1/consumer/agreements/{agreement_id}/receipt/")
    assert receipt.status_code == 200, receipt.content
    assert receipt.json() == result.json()["receipt"]
    replay = client.post(
        url, payload(cmd), format="json", HTTP_IDEMPOTENCY_KEY=str(cmd.idempotency_key)
    )
    assert replay.status_code == 200 and replay.json()["replayed"]
    client.credentials()
    assert (
        client.post(
            url, payload(cmd), format="json", HTTP_IDEMPOTENCY_KEY=str(cmd.idempotency_key)
        ).status_code
        == 403
    )
    assert Agreement.objects.count() == 1


@pytest.mark.parametrize(
    "change",
    [
        {"accepted": "true"},
        {"accepted": 1},
        {"accepted": False},
        {"accepted": None},
        {"amount": "1.00"},
        {"channel": "PORTAL"},
        {"expected_session_version": True},
        {"terms_schema_version": True},
        {"offer_option_id": 2},
        {"terms_hash": 12},
    ],
)
def test_api_rejects_untrusted_acceptance(world, consumer_client, change):
    _, actor, cmd, *_ = setup(world)
    consumer_client.cookies[settings.CONSUMER_COOKIE_NAME] = actor.credential
    response = consumer_client.post(
        f"/api/v1/consumer/negotiations/{cmd.session_id}/accept/",
        {**payload(cmd), **change},
        format="json",
        HTTP_IDEMPOTENCY_KEY=str(cmd.idempotency_key),
    )
    assert response.status_code == 400, response.content
    assert Agreement.objects.count() == 0


def test_public_gate_stays_closed(world, client):
    _, actor, cmd, *_ = setup(world)
    client.cookies[settings.CONSUMER_COOKIE_NAME] = actor.credential
    response = client.get(
        f"/api/v1/consumer/negotiations/{cmd.session_id}/offers/"
        f"{cmd.offer_revision_id}/options/{cmd.offer_option_id}/terms/"
    )
    assert response.status_code == 503


def test_terms_and_detail_endpoints(world, consumer_client):
    _, actor, cmd, _, presented, *_ = setup(world)
    consumer_client.cookies[settings.CONSUMER_COOKIE_NAME] = actor.credential
    url = (
        f"/api/v1/consumer/negotiations/{cmd.session_id}/offers/"
        f"{cmd.offer_revision_id}/options/{cmd.offer_option_id}/terms/"
    )
    response = consumer_client.get(url)
    assert response.status_code == 200 and response.json() == presented
    assert "no-store" in response["Cache-Control"]
    accepted = consumer_client.post(
        f"/api/v1/consumer/negotiations/{cmd.session_id}/accept/",
        payload(cmd),
        format="json",
        HTTP_IDEMPOTENCY_KEY=str(cmd.idempotency_key),
    )
    aid = accepted.json()["id"]
    detail = consumer_client.get(f"/api/v1/consumer/agreements/{aid}/")
    assert detail.status_code == 200 and detail.json()["receipt"] == accepted.json()["receipt"]
    assert (
        consumer_client.patch(
            f"/api/v1/consumer/agreements/{aid}/", {"status": "SETTLED"}, format="json"
        ).status_code
        == 405
    )
    assert (
        consumer_client.get(f"/api/v1/consumer/agreements/{aid}/?customer_id=known").status_code
        == 400
    )


@pytest.mark.parametrize("body", [[], None, "true", {}, {"accepted": True}])
def test_api_nonobjects_and_missing_fields(world, consumer_client, body):
    _, actor, cmd, *_ = setup(world)
    consumer_client.cookies[settings.CONSUMER_COOKIE_NAME] = actor.credential
    response = consumer_client.post(
        f"/api/v1/consumer/negotiations/{cmd.session_id}/accept/",
        body,
        format="json",
        HTTP_IDEMPOTENCY_KEY=str(cmd.idempotency_key),
    )
    assert response.status_code == 400


@pytest.mark.parametrize("body", [None, [{"accepted": True}], [], "true", 42, 1.5, True, False])
def test_accept_rejects_raw_nonobject_json_without_effects(world, consumer_client, body):
    _, actor, cmd, *_ = setup(world)
    consumer_client.cookies[settings.CONSUMER_COOKIE_NAME] = actor.credential
    session = NegotiationSession.objects.values().get()
    events = list(NegotiationEvent.objects.order_by("seq").values())
    response = consumer_client.post(
        f"/api/v1/consumer/negotiations/{cmd.session_id}/accept/",
        data=json.dumps(body),
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY=str(cmd.idempotency_key),
    )
    assert response.status_code == 400 and response.json() == {"code": "invalid_request"}
    assert "no-store" in response["Cache-Control"]
    for model in (Agreement, Consent, Installment, AgreementEvent, AgreementCommand, OutboxEvent):
        assert not model.objects.exists()
    assert NegotiationSession.objects.values().get() == session
    assert list(NegotiationEvent.objects.order_by("seq").values()) == events


@pytest.mark.parametrize(
    "change",
    [
        {"offer_option_id": "not-a-uuid"},
        {"offer_revision_id": "not-a-uuid"},
        {"terms_hash": "broken"},
        {"expected_session_version": 0},
        {"terms_schema_version": 2},
    ],
)
def test_accept_rejects_invalid_object_fields(world, consumer_client, change):
    _, actor, cmd, *_ = setup(world)
    consumer_client.cookies[settings.CONSUMER_COOKIE_NAME] = actor.credential
    response = consumer_client.post(
        f"/api/v1/consumer/negotiations/{cmd.session_id}/accept/",
        {**payload(cmd), **change},
        format="json",
        HTTP_IDEMPOTENCY_KEY=str(cmd.idempotency_key),
    )
    assert response.status_code == 400 and not Agreement.objects.exists()
