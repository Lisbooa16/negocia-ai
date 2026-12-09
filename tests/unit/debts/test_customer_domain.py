from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta, timezone
from unittest.mock import Mock
from uuid import uuid4

import pytest

from modules.debts.application.use_cases.create_customer import CreateCustomer
from modules.debts.application.use_cases.get_customer import GetCustomer
from modules.debts.application.use_cases.list_customers import ListCustomers
from modules.debts.application.use_cases.update_customer import UpdateCustomer
from modules.debts.domain.cpf import CPF
from modules.debts.domain.customer import Customer
from modules.debts.domain.exceptions import InvalidCustomerError
from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.domain.exceptions import TenantContextRequiredError

CPF_DIGITS = "00000000191"  # Mathematical fixture only; no claim about civil identity.


@pytest.mark.parametrize("raw", [CPF_DIGITS, "000.000.001-91"])
def test_cpf_normalization_and_private_representations(raw):
    cpf = CPF.from_value(raw)
    assert cpf.digits == CPF_DIGITS
    assert CPF_DIGITS not in repr(cpf) + str(cpf)
    with pytest.raises(FrozenInstanceError):
        cpf.digits = "secret"


@pytest.mark.parametrize(
    "raw",
    [
        None,
        191,
        1.91,
        True,
        b"00000000191",
        "",
        "0000000019",
        "000000001910",
        "00000000192",
        "00000000101",
        "00000000191 ",
        " 00000000191",
        "000-000-001.91",
        "x00000000191",
        "000.000.001/91",
        "\uff10" * 8 + "\uff11\uff19\uff11",
        *[str(i) * 11 for i in range(10)],
    ],
)
def test_invalid_cpf_is_sanitized(raw):
    with pytest.raises(InvalidCustomerError, match=r"^Invalid CPF$"):
        CPF.from_value(raw)


def customer():
    return Customer.create(uuid4(), "  Consumidor Exemplo Á  ", "a" * 64, "v1")


def test_customer_immutable_name_only_noop():
    row = customer()
    assert row.full_name == "Consumidor Exemplo Á"
    assert row.rename(" Consumidor Exemplo Á ") is row
    changed = row.rename("Outro Nome")
    assert changed.updated_at >= row.updated_at
    for attribute in ("id", "tenant_id", "cpf_fingerprint", "cpf_key_version", "created_at"):
        assert getattr(changed, attribute) == getattr(row, attribute)
    assert row.full_name not in repr(row)
    assert row.cpf_fingerprint not in repr(row)
    with pytest.raises(FrozenInstanceError):
        row.tenant_id = uuid4()


@pytest.mark.parametrize(
    "changes",
    [
        {"id": "uuid"},
        {"tenant_id": None},
        {"full_name": " "},
        {"full_name": "a" * 256},
        {"full_name": "Nome\nOutro"},
        {"full_name": "Nome\x00"},
        {"full_name": "Nome\u202e"},
        {"full_name": 1},
        {"cpf_fingerprint": "A" * 64},
        {"cpf_fingerprint": None},
        {"cpf_key_version": ""},
        {"cpf_key_version": "v1\x00"},
        {"created_at": datetime(2026, 1, 1)},
        {"updated_at": datetime(2000, 1, 1, tzinfo=UTC)},
        {"created_at": datetime(2026, 1, 1, tzinfo=timezone(timedelta(hours=3)))},
    ],
)
def test_customer_validation(changes):
    with pytest.raises(InvalidCustomerError):
        replace(customer(), **changes)


def test_use_cases_delegate_typed_operations():
    repository, fingerprinter = Mock(), Mock()
    context = TenantContext(uuid4())
    fingerprinter.fingerprint.return_value = ("a" * 64, "v1")
    CreateCustomer(repository, fingerprinter).execute(context, " Nome ", CPF_DIGITS)
    row = repository.create.call_args.args[1]
    assert row.tenant_id == context.tenant_id and row.full_name == "Nome"
    assert GetCustomer(repository).execute(context, row.id) == repository.get_by_id.return_value
    assert ListCustomers(repository).execute(context) == repository.list_page.return_value
    assert (
        UpdateCustomer(repository).execute(context, row.id, " Nome ")
        == repository.update_name.return_value
    )
    repository.update_name.assert_called_once_with(context, row.id, "Nome")


@pytest.mark.parametrize(
    "operation",
    [
        lambda r: CreateCustomer(r, Mock()).execute(None, "Nome", CPF_DIGITS),
        lambda r: GetCustomer(r).execute(None, uuid4()),
        lambda r: ListCustomers(r).execute(None),
        lambda r: UpdateCustomer(r).execute(None, uuid4(), "Nome"),
    ],
)
def test_use_cases_require_context_before_ports(operation):
    repository = Mock()
    with pytest.raises(TenantContextRequiredError):
        operation(repository)
    assert not repository.mock_calls


@pytest.mark.parametrize("offset,limit", [(-1, 20), (0, 0), (0, 101), (True, 20), (0, 1.5)])
def test_page_validation(offset, limit):
    repository = Mock()
    with pytest.raises(InvalidCustomerError):
        ListCustomers(repository).execute(TenantContext(uuid4()), offset, limit)
    assert not repository.mock_calls
