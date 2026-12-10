from dataclasses import replace
from datetime import timedelta
from uuid import uuid4

import pytest
from django.utils import timezone

from modules.audit.domain.exceptions import AuditUnavailableError
from modules.audit.infrastructure.django.models import AuditEvent
from modules.audit.infrastructure.repositories.events import DjangoAuditWriter
from modules.consumer_access.application.use_cases.access import IssueGrant
from modules.consumer_access.domain.entities import ConsumerAccessError, VerificationStatus
from modules.consumer_access.infrastructure.django.models import ConsumerGrant, ConsumerVerification
from modules.consumer_access.infrastructure.providers import (
    UnavailableIdentityVerifier,
    UnavailableSecureDelivery,
)
from modules.consumer_access.infrastructure.security.credentials import generate_grant
from modules.consumer_access.infrastructure.store import DjangoConsumerAccessStore

from .conftest import SyntheticDelivery, SyntheticVerifier, issue

pytestmark = pytest.mark.django_db


def test_runtime_issuance_unavailable_without_verifier(world):
    with pytest.raises(ConsumerAccessError):
        IssueGrant(
            UnavailableIdentityVerifier(),
            UnavailableSecureDelivery(),
            DjangoConsumerAccessStore(),
            generate_grant,
        ).execute("arbitrary")
    assert not ConsumerVerification.objects.exists() and not ConsumerGrant.objects.exists()


@pytest.mark.parametrize(
    "failure_action", ["consumer.verification.confirm", "consumer.grant.issue"]
)
def test_issue_audit_rollback(world, monkeypatch, failure_action):
    a, _, a1, *_ = world
    original = DjangoAuditWriter.append

    def append(self, event):
        if event.action == failure_action:
            raise AuditUnavailableError("synthetic")
        return original(self, event)

    monkeypatch.setattr(DjangoAuditWriter, "append", append)
    with pytest.raises(AuditUnavailableError):
        issue(a, a1)
    assert not ConsumerVerification.objects.exists()
    assert not ConsumerGrant.objects.exists()
    assert not AuditEvent.objects.filter(action__startswith="consumer.").exists()


@pytest.mark.parametrize("audit_down", [False, True])
def test_delivery_failure_always_revokes_and_does_not_log_credentials(
    world, monkeypatch, caplog, audit_down
):
    a, _, a1, *_ = world

    class FailingDelivery:
        def deliver(self, verification, credential):
            self.secret = credential
            if audit_down:

                def fail(*args, **kwargs):
                    raise AuditUnavailableError("synthetic")

                monkeypatch.setattr(DjangoAuditWriter, "append", fail)
            raise RuntimeError(credential)

    delivery = FailingDelivery()
    with pytest.raises(ConsumerAccessError) as error:
        issue(a, a1, delivery)
    assert error.value.code == "delivery_unavailable"
    assert ConsumerGrant.objects.get().status == "REVOKED"
    assert delivery.secret not in caplog.text
    assert delivery.secret not in str(error.value)


@pytest.mark.parametrize("condition", ["expired", "future", "revoked", "tenant", "cross_tenant"])
def test_verified_result_must_still_match_persisted_active_scope(world, condition):
    a, b, a1, *_ = world
    verification = SyntheticVerifier(a, a1).verify("synthetic-authenticated-evidence")
    if condition == "expired":
        verification = replace(
            verification,
            verified_at=timezone.now() - timedelta(days=1),
            expires_at=timezone.now() - timedelta(seconds=1),
        )
    elif condition == "future":
        verification = replace(verification, verified_at=timezone.now() + timedelta(minutes=1))
    elif condition == "revoked":
        verification = replace(
            verification, status=VerificationStatus.REVOKED, revoked_at=timezone.now()
        )
    elif condition == "tenant":
        a.status = "SUSPENDED"
        a.save()
    else:
        verification = replace(verification, tenant_id=b.id)
    with pytest.raises(ConsumerAccessError):
        DjangoConsumerAccessStore().issue(verification, generate_grant())
    assert not ConsumerGrant.objects.exists()


def test_verified_evidence_cannot_be_reused_or_reactivated(world):
    a, _, a1, *_ = world
    verification = SyntheticVerifier(a, a1).verify("synthetic-authenticated-evidence")
    store = DjangoConsumerAccessStore()
    store.issue(verification, generate_grant())
    with pytest.raises(ConsumerAccessError):
        store.issue(replace(verification, id=uuid4()), generate_grant())
    assert ConsumerGrant.objects.count() == 1


def test_external_calls_happen_outside_store_transaction(world):
    from django.db import connection

    a, _, a1, *_ = world

    class Verifier(SyntheticVerifier):
        def verify(self, evidence):
            self.depth = len(connection.atomic_blocks)
            return super().verify(evidence)

    class Delivery(SyntheticDelivery):
        def deliver(self, verification, credential):
            self.depth = len(connection.atomic_blocks)
            super().deliver(verification, credential)

    verifier, delivery = Verifier(a, a1), Delivery()
    IssueGrant(verifier, delivery, DjangoConsumerAccessStore(), generate_grant).execute(
        "synthetic-authenticated-evidence"
    )
    # A pytest wrapper may already exist, but issue's atomic block must not cover either call.
    assert verifier.depth == delivery.depth == len(connection.atomic_blocks)
