from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from modules.audit.infrastructure.django.models import AuditEvent
from modules.debts.infrastructure.django.models import (
    Contract,
    Customer,
    Debt,
    DebtBalanceVersion,
    ImportBatch,
)

from .balance_helpers import payload
from .balance_helpers import url as balance_url

pytestmark = pytest.mark.django_db
HEADER = (
    "cpf,full_name,contract_reference,debt_reference,original_amount,outstanding_amount,due_date\n"
)
ROW = "00000000191,Consumidor Exemplo,contract-001,debt-001,5000.00,5500.00,2026-08-10\n"


def url(tenant, grouping, batch=None):
    return f"/api/v1/tenants/{tenant.id}/portfolios/{grouping.id}/imports/" + (
        f"{batch}/" if batch else ""
    )


def post(client, tenant, grouping, key="import-001", text=None, **extra):
    return client.post(
        url(tenant, grouping),
        {
            "file": SimpleUploadedFile("input.csv", (text or HEADER + ROW).encode(), "text/csv"),
            **extra,
        },
        format="multipart",
        HTTP_IDEMPOTENCY_KEY=key,
    )


def test_create_replay_lookup_and_deduplication(imports):
    a, _, users, grouping, client = imports
    response = post(client, a, grouping)
    assert response.status_code == 201, response.data
    batch = response.json()["batch"]
    assert batch["customers_created"] == batch["contracts_created"] == batch["debts_created"] == 1
    replay = post(client, a, grouping)
    assert replay.status_code == 200 and replay.json() == dict(response.json(), replayed=True)
    assert client.get(url(a, grouping, batch["id"])).json() == batch
    assert (
        "no-store" in response["Cache-Control"]
        and "private" in response["Cache-Control"]
        and response["X-Correlation-ID"]
    )
    assert not {
        "content_fingerprint",
        "actor_id",
        "fingerprint_key_version",
        "idempotency_key",
    } & set(batch)
    event = AuditEvent.objects.get(action="import.complete", outcome="SUCCESS")
    assert (
        str(event.target_id) == batch["id"]
        and event.target_type == "IMPORT"
        and event.actor_id == users["ma"].pk
    )
    second = post(client, a, grouping, key="new-key")
    assert second.status_code == 201 and second.json()["batch"]["debts_skipped"] == 1
    assert (
        Customer.objects.count()
        == Contract.objects.count()
        == Debt.objects.count()
        == DebtBalanceVersion.objects.count()
        == 1
    )


def test_exact_bytes_and_record_conflicts(imports):
    a, _, _, grouping, client = imports
    assert post(client, a, grouping).status_code == 201
    assert post(client, a, grouping, text=HEADER + ROW.replace("5500", "5600")).status_code == 409
    assert (
        post(
            client, a, grouping, key="other", text=HEADER + ROW.replace("5500", "5600")
        ).status_code
        == 409
    )
    assert ImportBatch.objects.count() == 1


@pytest.mark.parametrize(
    "status,amount,reason",
    [
        ("OPEN", "4000.00", "BALANCE_CORRECTION"),
        ("SETTLED", "0.00", "SETTLEMENT_CONFIRMED"),
        ("CANCELLED", None, "INVALID_DEBT"),
    ],
)
def test_preserve_updated_and_terminal_debts(imports, status, amount, reason):
    a, _, _, grouping, client = imports
    assert post(client, a, grouping).status_code == 201
    debt = Debt.objects.get()
    assert client.post(balance_url(a, debt), payload(), format="json").status_code == 201
    command = payload(
        expected_version=2,
        external_update_reference="update-002",
        status=status,
        reason_code=reason,
    )
    if amount is None:
        command.pop("outstanding_amount")
    else:
        command["outstanding_amount"] = amount
    assert client.post(balance_url(a, debt), command, format="json").status_code == 201
    before = Debt.objects.values().get()
    snapshots = list(DebtBalanceVersion.objects.order_by("version").values())
    assert post(client, a, grouping, key="again").json()["batch"]["debts_skipped"] == 1
    assert post(client, a, grouping).status_code == 200
    assert (
        Debt.objects.values().get() == before
        and list(DebtBalanceVersion.objects.order_by("version").values()) == snapshots
    )
    assert before["balance_version"] == 3
    assert snapshots[0]["outstanding_amount"] == Decimal("5500")


def test_invalid_last_row_rolls_back(imports):
    a, _, _, grouping, client = imports
    response = post(
        client,
        a,
        grouping,
        text=HEADER + ROW + ROW.replace("debt-001", "debt-002").replace("5500.00", "invalid"),
    )
    assert response.status_code == 400 and response.json()["errors"][0]["line"] == 3
    assert (
        not Customer.objects.exists()
        and not Contract.objects.exists()
        and not Debt.objects.exists()
        and not ImportBatch.objects.exists()
    )
    assert AuditEvent.objects.filter(action="import.complete", outcome="DENIED").exists()
    assert not AuditEvent.objects.filter(
        action__in=["customer.create", "contract.create", "debt.create"], outcome="SUCCESS"
    ).exists()
    assert post(client, a, grouping).status_code == 201


@pytest.mark.parametrize("role", ["oa", "mb", "super", "external", "disabled", "inactive"])
def test_denied(imports, client_for, role):
    a, _, users, grouping, _ = imports
    client = client_for(users[role])
    assert post(client, a, grouping).status_code == 403
    assert client.get(url(a, grouping, uuid4())).status_code == 403


def test_csrf_and_unknown_fields(imports, client_for):
    a, _, users, grouping, client = imports
    assert post(client_for(users["ma"], csrf=False), a, grouping).status_code == 403
    assert post(client, a, grouping, extra="bad").status_code == 400


def test_missing_initial_snapshot_fails_closed(imports):
    a, _, _, grouping, client = imports
    assert post(client, a, grouping).status_code == 201
    DebtBalanceVersion.objects.all().delete()
    response = post(client, a, grouping, key="again")
    assert response.status_code == 503 and response.json()["code"] == "financial_state_unavailable"
    assert ImportBatch.objects.count() == 1


def test_audit_failure_rolls_back(imports):
    from modules.audit.domain.exceptions import AuditUnavailableError

    a, _, _, grouping, client = imports
    with patch(
        "modules.debts.infrastructure.repositories.django_import_repository.security_event",
        side_effect=AuditUnavailableError,
    ):
        response = post(client, a, grouping)
    assert response.status_code == 503
    assert (
        not Customer.objects.exists()
        and not Contract.objects.exists()
        and not Debt.objects.exists()
        and not DebtBalanceVersion.objects.exists()
        and not ImportBatch.objects.exists()
    )
    assert not AuditEvent.objects.filter(action="customer.create", outcome="SUCCESS").exists()
    assert post(client, a, grouping).status_code == 201
