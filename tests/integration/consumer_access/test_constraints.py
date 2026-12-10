from datetime import timedelta
from uuid import uuid4

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from modules.audit.infrastructure.django.models import AuditEvent
from modules.consumer_access.infrastructure.django.models import (
    ConsumerGrant,
    ConsumerSession,
    ConsumerVerification,
)
from modules.consumer_access.infrastructure.store import DjangoConsumerAccessStore

from .conftest import issue

pytestmark = pytest.mark.django_db


@pytest.fixture
def credentials(world):
    a, b, a1, a2, b1 = world
    values = []
    for tenant, customer in [(a, a1), (a, a2), (b, b1)]:
        grant_id, token = issue(tenant, customer)
        DjangoConsumerAccessStore().exchange(token)
        grant = ConsumerGrant.objects.get(id=grant_id)
        values.append(
            (
                ConsumerVerification.objects.get(id=grant.verification_id),
                grant,
                ConsumerSession.objects.get(grant=grant),
            )
        )
    return values


@pytest.mark.parametrize("sql", [False, True])
@pytest.mark.parametrize(
    "link", ["verification", "grant_customer", "grant_tenant", "session", "audit"]
)
def test_composite_scope_enforced_without_application(credentials, link, sql):
    if connection.vendor != "postgresql":
        pytest.skip("PostgreSQL composite FK enforcement")
    (v1, g1, s1), (v2, _g2, _s2), (v3, _g3, _s3) = credentials
    if link == "verification":
        row, field, value, name = v1, "customer_id", v3.customer_id, "cv_customer_scope_fk"
    elif link == "grant_customer":
        row, field, value, name = g1, "verification_id", v2.id, "cg_verification_scope_fk"
    elif link == "grant_tenant":
        row, field, value, name = g1, "verification_id", v3.id, "cg_verification_scope_fk"
    elif link == "session":
        row, field, value, name = s1, "verification_id", v2.id, "cs_grant_scope_fk"
    else:
        row = AuditEvent.objects.get(action="consumer.grant.consume", target_id=g1.id)
        field, value, name = "consumer_actor_id", v3.customer_id, "audit_consumer_scope_fk"
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        if link in ("verification", "grant_customer", "grant_tenant"):
            # Insert an incompatible child, avoiding ON UPDATE RESTRICT on existing descendants.
            fields = {f.attname: getattr(row, f.attname) for f in row._meta.concrete_fields}
            fields.update(id=uuid4(), **{field: value})
            if isinstance(row, ConsumerVerification):
                fields["evidence_reference"] = uuid4().hex
            else:
                fields["token_digest"] = uuid4().hex * 2
            if sql:
                columns = ", ".join(f'"{name}"' for name in fields)
                placeholders = ", ".join(["%s"] * len(fields))
                with connection.cursor() as cursor:
                    cursor.execute(
                        f'INSERT INTO "{row._meta.db_table}" ({columns}) VALUES ({placeholders})',
                        list(fields.values()),
                    )
            else:
                type(row).objects.create(**fields)
        elif sql:
            with connection.cursor() as cursor:
                cursor.execute(
                    f'UPDATE "{row._meta.db_table}" SET "{field}"=%s WHERE id=%s', [value, row.pk]
                )
        else:
            type(row).objects.filter(pk=row.pk).update(**{field: value})
    assert error.value.__cause__.diag.constraint_name == name
    assert error.value.__cause__.sqlstate == "23503"


@pytest.mark.parametrize(
    "model,changes,constraint",
    [
        (ConsumerVerification, {"status": "UNKNOWN"}, "cv_state"),
        (ConsumerVerification, {"verification_method": "STAFF_DECLARED"}, "cv_method"),
        (ConsumerVerification, {"status": "REVOKED"}, "cv_state"),
        (ConsumerVerification, {"provider": "invalid@email"}, "cv_provider"),
        (ConsumerVerification, {"evidence_reference": "personal data"}, "cv_evidence"),
        (ConsumerGrant, {"status": "ISSUED"}, "cg_state"),
        (ConsumerGrant, {"status": "REVOKED"}, "cg_state"),
        (ConsumerGrant, {"token_digest": "g" * 64}, "cg_digest"),
        (ConsumerSession, {"session_digest": "0" * 63}, "cs_digest"),
        (AuditEvent, {"actor_id": 1}, "audit_valid_actor"),
        (AuditEvent, {"actor_verified": False}, "audit_valid_actor"),
        (AuditEvent, {"tenant_id": None}, "audit_valid_actor"),
        (AuditEvent, {"actor_kind": "STAFF"}, "audit_valid_actor"),
        (AuditEvent, {"consumer_session_id": None}, "audit_valid_actor"),
    ],
)
def test_check_constraints(credentials, model, changes, constraint):
    row = (
        model.objects.filter(action="consumer.grant.consume").first()
        if model is AuditEvent
        else model.objects.first()
    )
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        model.objects.filter(pk=row.pk).update(**changes)
    if connection.vendor == "postgresql":
        assert error.value.__cause__.diag.constraint_name == constraint
        assert error.value.__cause__.sqlstate == "23514"


@pytest.mark.parametrize(
    "model,field",
    [
        (ConsumerGrant, "token_digest"),
        (ConsumerSession, "session_digest"),
        (ConsumerSession, "grant_id"),
    ],
)
def test_unique_credentials_and_one_session_per_grant(credentials, model, field):
    rows = list(model.objects.order_by("id")[:2])
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        model.objects.filter(pk=rows[1].pk).update(**{field: getattr(rows[0], field)})
    if connection.vendor == "postgresql":
        assert error.value.__cause__.sqlstate == "23505"


@pytest.mark.parametrize(
    "model,changes,constraint",
    [
        (ConsumerGrant, lambda now: {"consumed_at": now - timedelta(days=1)}, "cg_consumed_time"),
        (
            ConsumerGrant,
            lambda now: {
                "expires_at": now - timedelta(days=1),
                "status": "ISSUED",
                "consumed_at": None,
            },
            "cg_expiry",
        ),
        (ConsumerSession, lambda now: {"expires_at": now - timedelta(days=1)}, "cs_expiry"),
        (ConsumerVerification, lambda now: {"expires_at": now - timedelta(days=1)}, "cv_expiry"),
        (ConsumerSession, lambda now: {"revoked_at": now - timedelta(days=1)}, "cs_revoked_time"),
    ],
)
def test_timestamp_consistency(credentials, model, changes, constraint):
    row = model.objects.first()
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        model.objects.filter(pk=row.pk).update(**changes(timezone.now()))
    if connection.vendor == "postgresql":
        assert error.value.__cause__.diag.constraint_name == constraint


def test_foreign_keys_validated_restrict_and_not_deferrable(credentials):
    if connection.vendor != "postgresql":
        pytest.skip("pg_constraint catalog")
    names = [
        "cv_customer_scope_fk",
        "cg_verification_scope_fk",
        "cs_grant_scope_fk",
        "audit_consumer_scope_fk",
    ]
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT conname,convalidated,condeferrable,confupdtype,confdeltype "
            "FROM pg_constraint WHERE conname = ANY(%s)",
            [names],
        )
        found = cursor.fetchall()
    assert len(found) == 4
    assert all(
        valid and not deferred and update == delete == "r"
        for _, valid, deferred, update, delete in found
    )
