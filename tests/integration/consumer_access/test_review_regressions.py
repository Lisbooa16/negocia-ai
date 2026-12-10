from io import BytesIO
from uuid import uuid4

import pytest
from django.db import IntegrityError, OperationalError, connection, transaction
from rest_framework.authentication import CSRFCheck
from rest_framework.parsers import JSONParser
from rest_framework.test import APIRequestFactory

from modules.audit.domain.exceptions import AuditUnavailableError
from modules.audit.infrastructure.django.models import AuditEvent
from modules.audit.infrastructure.repositories.events import DjangoAuditWriter
from modules.audit.infrastructure.service import record
from modules.consumer_access.domain.entities import ConsumerAccessError
from modules.consumer_access.infrastructure.security.credentials import generate_grant
from modules.consumer_access.interfaces.api.views import ExchangeView, LogoutView

from .conftest import debt, login

pytestmark = pytest.mark.django_db
BASE = "/api/v1/consumer/"


@pytest.mark.parametrize("view", [ExchangeView, LogoutView])
@pytest.mark.parametrize(
    "content_type",
    [
        "application/json",
        "application/x-www-form-urlencoded",
        "multipart/form-data; boundary=synthetic",
        "text/plain",
    ],
)
@pytest.mark.parametrize("length", ["declared", "missing", "underreported"])
def test_body_cap_precedes_all_parsing_and_csrf(
    consumer_client, monkeypatch, view, content_type, length
):
    payload = b"x" * 4096
    request = APIRequestFactory().generic(
        "POST", BASE + "auth/exchange/", payload, content_type=content_type
    )
    reads = []

    class TrackingStream(BytesIO):
        def read(self, size=-1):
            reads.append(size)
            return super().read(size)

    # Model upstream input even when the transport length is absent or inaccurate.
    request._stream = TrackingStream(payload)
    if length == "missing":
        request.META.pop("CONTENT_LENGTH", None)
    elif length == "underreported":
        request.META["CONTENT_LENGTH"] = "10"

    def forbidden(*args, **kwargs):
        raise AssertionError("Oversized input reached CSRF, parser or business quota")

    monkeypatch.setattr(request, "_load_post_and_files", forbidden)
    monkeypatch.setattr(CSRFCheck, "process_view", forbidden)
    monkeypatch.setattr(JSONParser, "parse", forbidden)
    monkeypatch.setattr(
        "modules.consumer_access.interfaces.api.views.RedisConsumerRateLimiter.consume", forbidden
    )
    response = view.as_view()(request)
    assert response.status_code == 413 and response.data == {"code": "request_too_large"}
    assert reads == ([] if length == "declared" else [1025])
    assert "no-store" in response["Cache-Control"]


@pytest.mark.parametrize(
    "scenario,action,outcome,reason",
    [
        ("csrf", "consumer.grant.consume", "DENIED", "CSRF_REJECTED"),
        ("invalid", "consumer.grant.consume", "DENIED", "INVALID_CREDENTIALS"),
        ("malformed", "consumer.grant.consume", "DENIED", "INVALID_CREDENTIALS"),
        ("quota", "consumer.grant.consume", "DENIED", "RATE_LIMITED"),
        ("redis", "consumer.grant.consume", "FAILURE", "RATE_LIMITER_UNAVAILABLE"),
        ("finance", "consumer.debt.list", "FAILURE", "PERSISTENCE_FAILURE"),
        ("audit", "consumer.debt.list", "FAILURE", "PERSISTENCE_FAILURE"),
        ("database", "consumer.grant.consume", "FAILURE", "PERSISTENCE_FAILURE"),
        ("foreign", "consumer.debt.read", "DENIED", "RESOURCE_NOT_FOUND_OR_OUT_OF_SCOPE"),
    ],
)
def test_failure_audit_preserves_cause_and_only_proven_scope(
    world, consumer_client, monkeypatch, scenario, action, outcome, reason
):
    a, _, a1, *_ = world
    authenticated = scenario in {"finance", "audit", "foreign"}
    if authenticated:
        row = debt(a, a1)
        login(consumer_client, a, a1)
    if scenario == "finance":
        row.outstanding_amount = "150.00"
        row.save()
    elif scenario == "audit":
        append = DjangoAuditWriter.append

        def fail_success(self, event):
            if event.action == action and event.outcome == "SUCCESS":
                raise AuditUnavailableError("synthetic")
            return append(self, event)

        monkeypatch.setattr(DjangoAuditWriter, "append", fail_success)
    elif scenario in {"quota", "redis", "database"}:

        def fail(*args, **kwargs):
            if scenario == "database":
                raise OperationalError("synthetic")
            raise ConsumerAccessError(
                "rate_limited" if scenario == "quota" else "rate_limiter_unavailable",
                429 if scenario == "quota" else 503,
                30 if scenario == "quota" else 0,
            )

        monkeypatch.setattr(
            "modules.consumer_access.interfaces.api.views.RedisConsumerRateLimiter.consume", fail
        )
    elif scenario == "csrf":
        consumer_client.credentials(HTTP_X_CSRFTOKEN="a" * 64)
    if authenticated:
        path = f"debts/{uuid4()}/" if scenario == "foreign" else "debts/"
        response = consumer_client.get(BASE + path)
    else:
        response = consumer_client.post(
            BASE + "auth/exchange/",
            {"token": "malformed" if scenario == "malformed" else generate_grant()},
            format="json",
        )
    assert response.status_code == (
        {"csrf": 403, "invalid": 403, "malformed": 400, "quota": 429, "foreign": 404}.get(
            scenario, 503
        )
    )
    event = AuditEvent.objects.get(correlation_id=response["X-Correlation-ID"])
    assert (event.action, event.outcome, event.reason_code) == (action, outcome, reason)
    assert event.target_id is None and event.target_type is None
    assert event.tenant_id == (a.id if authenticated else None)
    assert event.actor_kind == ("CONSUMER" if authenticated else "ANONYMOUS")
    assert event.consumer_actor_id == (a1.id if authenticated else None)
    assert "outstanding_amount" not in response.json()


@pytest.mark.parametrize(
    "action", ["consumer.grant.consume", "consumer.debt.list", "consumer.debt.read"]
)
def test_consumer_events_without_resource_have_no_target_pair(action):
    record(action, mandatory=True)
    event = AuditEvent.objects.get(action=action)
    assert event.target_id is event.target_type is None
    record(action, result="invalid_credentials")
    assert AuditEvent.objects.get(action=action, outcome="DENIED").target_type is None


@pytest.mark.parametrize(
    "result,invalid_outcome",
    [
        ("rate_limiter_unavailable", "DENIED"),
        ("limited", "FAILURE"),
    ],
)
def test_database_rejects_confusing_consumer_outages_with_denials(result, invalid_outcome):
    record("consumer.grant.consume", result=result)
    event = AuditEvent.objects.get()
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        AuditEvent.objects.filter(pk=event.pk).update(outcome=invalid_outcome)
    if connection.vendor == "postgresql":
        assert error.value.__cause__.sqlstate == "23514"
        assert error.value.__cause__.diag.constraint_name == "audit_valid_result"
