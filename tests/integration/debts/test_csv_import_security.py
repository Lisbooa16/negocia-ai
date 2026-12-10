from unittest.mock import patch
from uuid import uuid4

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from redis import Redis

from modules.audit.infrastructure.django.models import AuditEvent
from modules.debts.domain.import_errors import ImportFailureError
from modules.debts.infrastructure.django.models import (
    Contract,
    Customer,
    CustomerCPFKey,
    Debt,
    DebtBalanceVersion,
    ImportBatch,
)
from modules.debts.infrastructure.repositories.django_import_repository import entity
from modules.debts.infrastructure.security.import_fingerprinter import fingerprint
from modules.debts.infrastructure.security.import_rate_limiter import RedisImportRateLimiter
from modules.tenancy.application.tenant_context import TenantContext

from .portfolio_helpers import create as portfolio
from .portfolio_helpers import creditor
from .test_csv_import_api import HEADER, ROW, post, url

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("kind", ["customer", "contract", "debt", "snapshot", "batch"])
def test_failure_after_each_insert_rolls_back(imports, kind):
    a, _, _, grouping, client = imports
    model = {
        "customer": Customer,
        "contract": Contract,
        "debt": Debt,
        "snapshot": DebtBalanceVersion,
        "batch": ImportBatch,
    }[kind]
    original = model.objects.create

    def fail(*args, **kwargs):
        original(*args, **kwargs)
        raise DatabaseError("synthetic failure")

    with patch.object(model.objects, "create", side_effect=fail):
        response = post(client, a, grouping)
    assert response.status_code == 503
    assert all(
        not m.objects.exists() for m in (Customer, Contract, Debt, DebtBalanceVersion, ImportBatch)
    )
    assert not AuditEvent.objects.filter(
        action__in=["customer.create", "contract.create", "debt.create", "import.complete"],
        outcome="SUCCESS",
    ).exists()
    assert post(client, a, grouping).status_code == 201


def test_existing_name_preserved_and_batch_counts(imports):
    a, _, _, grouping, client = imports
    assert post(client, a, grouping).status_code == 201
    before = Customer.objects.values().get()
    text = HEADER + ROW.replace("Consumidor Exemplo", "Outro Nome").replace("debt-001", "debt-002")
    response = post(client, a, grouping, key="new", text=text)
    assert response.status_code == 201 and response.json()["batch"]["customers_reused"] == 1
    assert Customer.objects.values().get() == before


def test_contract_cannot_change_customer(imports):
    a, _, _, grouping, client = imports
    assert post(client, a, grouping).status_code == 201
    response = post(
        client,
        a,
        grouping,
        key="new",
        text=HEADER + ROW.replace("00000000191", "00000000272").replace("debt-001", "debt-002"),
    )
    assert response.status_code == 409 and Customer.objects.count() == 1


def test_scope_and_other_manager(imports, client_for):
    from modules.identity.infrastructure.django.models import Membership, User

    a, b, _, grouping, client = imports
    assert post(client, a, grouping).status_code == 201
    batch = ImportBatch.objects.get()
    foreign = portfolio(b, creditor(b))
    assert post(client, a, foreign).status_code == 404
    assert client.get(url(a, grouping, uuid4())).status_code == 404
    assert client.get(url(a, foreign, batch.id)).status_code == 404
    manager = User.objects.create_user("another-manager", password="synthetic")
    Membership.objects.create(user=manager, tenant_id=a.id, role="MANAGER", status="ACTIVE")
    assert post(client_for(manager), a, grouping).json()["replayed"]


@pytest.mark.parametrize("mode", ["missing", "changed"])
def test_key_fail_closed(imports, settings, mode):
    a, _, _, grouping, client = imports
    if mode == "missing":
        CustomerCPFKey.objects.all().delete()
    else:
        settings.CUSTOMER_CPF_HMAC_KEY = "AQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQE="
    assert post(client, a, grouping).status_code == 503
    assert not ImportBatch.objects.exists()


def test_fingerprint_scope_and_exact_bytes(imports):
    a, b, users, grouping, _ = imports
    ctx = TenantContext(a.id, users["ma"].pk)
    raw = (HEADER + ROW).encode()
    first = fingerprint(ctx, grouping.id, raw)
    assert first == fingerprint(ctx, grouping.id, raw)
    assert first != fingerprint(ctx, uuid4(), raw)
    assert first != fingerprint(TenantContext(b.id, users["mb"].pk), grouping.id, raw)
    assert first != fingerprint(ctx, grouping.id, b"\xef\xbb\xbf" + raw)
    assert first != fingerprint(ctx, grouping.id, raw.replace(b"\n", b"\r\n"))


@pytest.mark.parametrize("mode", ["bytes", "multiple", "unknown", "empty_key"])
def test_upload_rejections(imports, settings, mode):
    a, _, _, grouping, client = imports
    if mode == "bytes":
        settings.IMPORT_MAX_FILE_BYTES = 100
        response = post(client, a, grouping)
        assert response.status_code == 413
    elif mode == "multiple":
        response = client.post(
            url(a, grouping),
            {"file": [SimpleUploadedFile("a.csv", b"a"), SimpleUploadedFile("b.csv", b"b")]},
            format="multipart",
            HTTP_IDEMPOTENCY_KEY="key",
        )
        assert response.status_code == 400
    elif mode == "unknown":
        assert post(client, a, grouping, extra="field").status_code == 400
    else:
        assert post(client, a, grouping, key="").status_code == 400
    assert not ImportBatch.objects.exists()


def test_real_redis_quotas_and_expiry(settings):
    if not settings.LOGIN_REDIS_URL:
        pytest.skip("Real Redis required")
    limiter = RedisImportRateLimiter()
    actor, tenant = 987654321, uuid4().hex
    keys = [limiter.key("actor", str(actor)), limiter.key("tenant", tenant)]
    settings.IMPORT_RATE_LIMIT_ACTOR = 1
    settings.IMPORT_RATE_LIMIT_TENANT = 2
    with Redis.from_url(limiter.url) as redis:
        redis.delete(*keys)
        try:
            limiter.consume_import(actor, tenant)
            with pytest.raises(ImportFailureError) as exc:
                limiter.consume_import(actor, tenant)
            assert exc.value.status == 429 and exc.value.retry_after > 0
            assert redis.ttl(keys[0]) > 0 and redis.ttl(keys[1]) > 0
            assert "portfolio-import" in keys[0] and "login" not in keys[0]
        finally:
            redis.delete(*keys)


def test_limiter_outage_and_http_retry(imports):
    a, _, _, grouping, client = imports
    for status, code in [(429, "import_limited"), (503, "import_limiter_unavailable")]:
        with patch(
            "modules.debts.interfaces.api.import_views.RedisImportRateLimiter.consume_import",
            side_effect=ImportFailureError(code, status, 60 if status == 429 else None),
        ):
            response = post(client, a, grouping)
        assert response.status_code == status and response.json()["code"] == code
        if status == 429:
            assert response["Retry-After"] == "60"
    assert not ImportBatch.objects.exists()


def test_key_revalidation_inside_financial_transaction(imports):
    a, _, _, grouping, client = imports
    with patch(
        "modules.debts.infrastructure.repositories.django_import_repository.verify_key",
        return_value=(bytes(range(32)), "v2"),
    ):
        assert post(client, a, grouping).status_code == 503
    assert not ImportBatch.objects.exists() and not Customer.objects.exists()


def test_invalid_initial_snapshot_fails_closed(imports):
    a, _, _, grouping, client = imports
    assert post(client, a, grouping).status_code == 201
    with patch(
        "modules.debts.infrastructure.repositories.django_import_repository.snapshot_entity",
        side_effect=ValueError("synthetic"),
    ):
        assert post(client, a, grouping, key="again").status_code == 503
    assert ImportBatch.objects.count() == 1


def test_invalid_batch_identifier_is_sanitized(imports):
    a, _, _, grouping, client = imports
    response = client.get(url(a, grouping, "invalid-uuid"))
    assert response.status_code == 404 and "invalid-uuid" not in str(response.data)


@pytest.mark.parametrize(
    "change,constraint",
    [
        (dict(content_fingerprint="bad"), "import_fingerprint_valid"),
        (dict(fingerprint_key_version="!"), "import_key_version_valid"),
        (dict(idempotency_key="!"), "import_idempotency_valid"),
        (dict(status="PENDING"), "import_schema_status_valid"),
        (dict(actor_id=0), "import_actor_positive"),
        (dict(total_rows=0), "import_counts_valid"),
        (dict(debts_created=2), "import_debt_counts_valid"),
        (dict(customers_created=2), "import_counts_valid"),
        (dict(contracts_created=0), "import_counts_valid"),
    ],
)
def test_database_constraints(imports, change, constraint):
    a, _, _, grouping, client = imports
    assert post(client, a, grouping).status_code == 201
    with pytest.raises(IntegrityError) as exc, transaction.atomic():
        ImportBatch.objects.update(**change)
    if connection.vendor == "postgresql":
        assert exc.value.__cause__.diag.constraint_name == constraint


def test_unique_and_composite_scope(imports):
    a, b, _, grouping, client = imports
    assert post(client, a, grouping).status_code == 201
    original = ImportBatch.objects.get()
    values = {n: getattr(original, n) for n in entity(original).__dataclass_fields__}
    values["id"] = uuid4()
    with pytest.raises(IntegrityError) as exc, transaction.atomic():
        ImportBatch.objects.create(**values)
    if connection.vendor == "postgresql":
        assert exc.value.__cause__.diag.constraint_name == "import_portfolio_key_unique"
        with pytest.raises(IntegrityError) as exc, transaction.atomic():
            ImportBatch.objects.filter(pk=original.pk).update(tenant_id=b.id)
        assert exc.value.__cause__.diag.constraint_name == "import_tenant_portfolio_fk"


@pytest.mark.django_db(transaction=True)
def test_migration_roundtrip_preserves_neg26(world):
    from .balance_helpers import update
    from .financial_helpers import create_debt, setup

    a, _, users = world
    resources = setup(a)
    debt = create_debt(a, resources[3], resources[2])
    update(a, users["ma"], debt)
    models = [Customer, Contract, Debt, DebtBalanceVersion, AuditEvent]
    before = [list(m.objects.order_by("pk").values()) for m in models]
    leaves = MigrationExecutor(connection).loader.graph.leaf_nodes()
    try:
        for _ in range(2):
            MigrationExecutor(connection).migrate(
                [
                    ("debts", "0007_initial_balance_snapshot_open"),
                    ("audit", "0008_remove_auditevent_audit_valid_result_and_more"),
                ]
            )
            MigrationExecutor(connection).migrate(leaves)
            assert before == [list(m.objects.order_by("pk").values()) for m in models]
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT convalidated, condeferrable FROM pg_constraint WHERE conname='import_tenant_portfolio_fk'"
                )
                assert cursor.fetchone() == (True, False)
                cursor.execute(
                    "SELECT count(*) FROM pg_constraint WHERE conname IN ('portfolio_tenant_creditor_fk','contract_tenant_creditor_fk','contract_tenant_customer_fk','debt_tenant_creditor_fk','debt_tenant_contract_fk','debt_tenant_portfolio_fk','balance_tenant_debt_fk')"
                )
                assert cursor.fetchone()[0] == 7
    finally:
        MigrationExecutor(connection).migrate(leaves)
