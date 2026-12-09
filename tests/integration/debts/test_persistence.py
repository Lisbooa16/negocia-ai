import base64
import hashlib
import hmac
from dataclasses import replace
from io import StringIO
from uuid import uuid4

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext

from modules.audit.infrastructure.django.models import AuditEvent
from modules.debts.domain.cpf import CPF
from modules.debts.domain.exceptions import CustomerKeyUnavailableError, CustomerNotFoundError
from modules.debts.infrastructure.django.models import Customer, CustomerCPFKey
from modules.debts.infrastructure.repositories.django_customer_repository import (
    DjangoCustomerRepository,
)
from modules.debts.infrastructure.security.hmac_cpf_fingerprinter import (
    HMACCPFFingerprinter,
    initialize_key,
)
from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.domain.exceptions import TenantContextRequiredError, TenantScopeViolationError

from .conftest import CPF_DIGITS, create, url

pytestmark = pytest.mark.django_db


def test_hmac_canonical_format_and_storage(world, settings):
    a, b, _ = world
    row = create(a)
    key = base64.b64decode(settings.CUSTOMER_CPF_HMAC_KEY)
    expected = hmac.new(
        key,
        b"negocia-ai:customer-cpf:v1\x00v1\x00" + a.id.bytes + CPF_DIGITS.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    assert row.cpf_fingerprint == expected
    assert expected != hashlib.sha256(CPF_DIGITS.encode()).hexdigest()
    adapter = HMACCPFFingerprinter()
    assert adapter.fingerprint(TenantContext(a.id), CPF.from_value("000.000.001-91")) == (
        expected,
        "v1",
    )
    assert adapter.fingerprint(TenantContext(b.id), CPF.from_value(CPF_DIGITS))[0] != expected
    with connection.cursor() as cursor:
        cursor.execute("SELECT * FROM debts_customer")
        columns = [column[0] for column in cursor.description]
        values = cursor.fetchall()
        cursor.execute("SELECT * FROM debts_customercpfkey")
        anchor = cursor.fetchall()
    assert "cpf" not in columns
    assert CPF_DIGITS not in str(values)
    assert settings.CUSTOMER_CPF_HMAC_KEY not in str(anchor)
    assert str(key) not in str(anchor)


@pytest.mark.parametrize(
    "changes", [{"cpf_fingerprint": "x"}, {"full_name": ""}, {"cpf_key_version": ""}, {}]
)
def test_database_constraints(world, changes):
    a, _, _ = world
    row = create(a)
    values = dict(Customer.objects.values().get(pk=row.id))
    values.update(id=uuid4(), **changes)
    with pytest.raises(IntegrityError), transaction.atomic():
        Customer.objects.create(**values)
    assert Customer.objects.count() == 1


def test_unrelated_integrity_error_is_not_duplicate(world):
    a, _, _ = world
    row = create(a)
    with pytest.raises(IntegrityError):
        DjangoCustomerRepository().create(
            TenantContext(a.id), replace(row, cpf_fingerprint="b" * 64)
        )
    assert Customer.objects.count() == 1


@pytest.mark.parametrize(
    "key,version",
    [
        ("", "v1"),
        ("not-base64!", "v1"),
        (base64.b64encode(b"short").decode(), "v1"),
        (base64.b64encode(b"different-synthetic-key-32-bytes!!").decode(), "v1"),
        (None, "v1"),
        ("AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8=", "v2"),
        ("AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8=", ""),
    ],
)
def test_invalid_or_changed_key_fails_closed(world, settings, client_for, key, version):
    a, _, users = world
    create(a)
    settings.CUSTOMER_CPF_HMAC_KEY, settings.CUSTOMER_CPF_HMAC_KEY_VERSION = key, version
    response = client_for(users["ma"]).post(
        url(a), {"full_name": "Nome", "cpf": CPF_DIGITS}, format="json"
    )
    assert response.status_code == 503
    assert Customer.objects.count() == 1
    assert AuditEvent.objects.filter(action="customer.create", outcome="SUCCESS").count() == 1
    with pytest.raises(CommandError):
        call_command("initialize_customer_cpf_key", stdout=StringIO())


def test_missing_anchor_cannot_be_recreated_with_existing_customers(world):
    a, _, _ = world
    create(a)
    CustomerCPFKey.objects.all().delete()
    with pytest.raises(CustomerKeyUnavailableError):
        create(a)
    with pytest.raises(CustomerKeyUnavailableError):
        initialize_key()
    assert not CustomerCPFKey.objects.exists()


def test_initialization_explicit_and_idempotent(world):
    a, _, _ = world
    CustomerCPFKey.objects.all().delete()
    with pytest.raises(CustomerKeyUnavailableError):
        create(a)
    call_command("initialize_customer_cpf_key", stdout=StringIO())
    anchor = CustomerCPFKey.objects.get()
    call_command("initialize_customer_cpf_key", stdout=StringIO())
    assert CustomerCPFKey.objects.count() == 1
    assert CustomerCPFKey.objects.get().verifier == anchor.verifier
    assert create(a)


@pytest.mark.parametrize(
    "operation",
    [
        lambda r, c: r.get_by_id(None, c.id),
        lambda r, c: r.get_by_fingerprint(None, c.cpf_fingerprint),
        lambda r, c: r.list_page(None, 0, 20),
        lambda r, c: r.update_name(None, c.id, "Nome"),
        lambda r, c: r.create(None, c),
    ],
)
def test_missing_context_rejected_before_sql(world, django_assert_num_queries, operation):
    a, _, _ = world
    row = create(a)
    with django_assert_num_queries(0), pytest.raises(TenantContextRequiredError):
        operation(DjangoCustomerRepository(), row)


def test_foreign_entity_rejected_before_sql(world, django_assert_num_queries):
    a, b, _ = world
    row = create(a)
    with django_assert_num_queries(0), pytest.raises(TenantScopeViolationError):
        DjangoCustomerRepository().create(TenantContext(b.id), row)


def test_fingerprint_lookup_always_scoped(world):
    a, b, _ = world
    row = create(a)
    repository = DjangoCustomerRepository()
    assert repository.get_by_fingerprint(TenantContext(a.id), row.cpf_fingerprint) == row
    with CaptureQueriesContext(connection) as queries, pytest.raises(CustomerNotFoundError):
        repository.get_by_fingerprint(TenantContext(b.id), row.cpf_fingerprint)
    customer_queries = [q["sql"] for q in queries if 'FROM "debts_customer"' in q["sql"]]
    assert customer_queries and all('"tenant_id"' in q for q in customer_queries)


@pytest.mark.parametrize("operation", ["create", "update"])
def test_outer_rollback_reverts_customer_and_event(world, operation):
    a, _, _ = world
    row = create(a) if operation == "update" else None
    event_count = AuditEvent.objects.count()
    with pytest.raises(RuntimeError), transaction.atomic():
        if row:
            DjangoCustomerRepository().update_name(TenantContext(a.id), row.id, "Outro")
        else:
            create(a)
        raise RuntimeError("rollback")
    assert AuditEvent.objects.count() == event_count
    if row:
        assert Customer.objects.get(pk=row.id).full_name == row.full_name
    else:
        assert not Customer.objects.exists()
