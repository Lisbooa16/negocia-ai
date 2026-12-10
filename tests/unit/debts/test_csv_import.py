from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from modules.debts.domain.exceptions import InvalidFinancialError
from modules.debts.domain.import_batch import ImportBatch, ImportStatus
from modules.debts.domain.import_errors import ImportFailureError, InvalidImportError
from modules.debts.domain.import_row import CSV_HEADER
from modules.debts.infrastructure.importers.csv_import_parser import CSVImportParser

HEADER = ",".join(CSV_HEADER)
ROW = "00000000191,Consumidor Exemplo,contract-001,debt-001,5000.00,5500.00,2026-08-10"


def content(row=ROW, header=HEADER):
    return f"{header}\n{row}\n".encode()


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
@pytest.mark.parametrize("bom", [b"", b"\xef\xbb\xbf"])
def test_csv_formats(newline, bom):
    rows = CSVImportParser().parse(bom + content().replace(b"\n", newline.encode()))
    assert rows[0].line == 2 and rows[0].original_amount == Decimal("5000")
    assert "00000000191" not in repr(rows) and "5000" not in repr(rows)
    with pytest.raises(FrozenInstanceError):
        rows[0].line = 3


def test_quotes_and_normalization():
    row = ROW.replace("Consumidor Exemplo", '"Consumidor, Exemplo"').replace("debt-001", "DEBT-001")
    result = CSVImportParser().parse(content(row))[0]
    assert result.full_name == "Consumidor, Exemplo" and result.debt_reference == "debt-001"
    assert (
        CSVImportParser().parse(content(ROW.replace("00000000191", "000.000.001-91")))[0].cpf
        == result.cpf
    )


def test_quoted_escapes_and_literal_quote():
    for name, expected in [
        ('"Consumidor ""Exemplo"""', 'Consumidor "Exemplo"'),
        ('Consumidor "Exemplo', 'Consumidor "Exemplo'),
    ]:
        assert (
            CSVImportParser().parse(content(ROW.replace("Consumidor Exemplo", name)))[0].full_name
            == expected
        )


def test_multiline_field_stops_before_csv_allocation():
    with pytest.raises(InvalidImportError) as error:
        CSVImportParser().parse(
            content(ROW.replace("Consumidor Exemplo", '"' + "x\n" * 50000 + '"'))
        )
    assert error.value.errors[0].line == 2 and error.value.errors[0].code == "invalid_characters"


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"\xff",
        HEADER.encode(),
        content(header=HEADER + ",extra"),
        content(header=HEADER.replace("cpf", "full_name")),
        content(header=HEADER.replace("cpf,", "")),
        content(header=",".join(reversed(CSV_HEADER))),
        content(ROW + ",extra"),
        content(ROW.rsplit(",", 1)[0]),
        content(ROW + "\n\n"),
        content('"unclosed'),
        content(ROW.replace("Consumidor Exemplo", '"Name\nOther"')),
        content(ROW.replace("Consumidor Exemplo", "Name\x00")),
        content(ROW.replace("Consumidor Exemplo", "Name\tOther")),
        content(ROW.replace("Consumidor Exemplo", "a" * 1025)),
        content(ROW.replace("00000000191", "11111111111")),
        content(ROW.replace("2026-08-10", "2026-02-30")),
        content(ROW.replace("2026-08-10", "20260810")),
        content(ROW.replace("5500.00", "1e3")),
        content(ROW.replace("5500.00", "NaN")),
        content(ROW.replace("5500.00", "0.00")),
        content(ROW.replace("5500.00", "1.001")),
        content(ROW.replace("5500.00", "-1.00")),
    ],
)
def test_invalid_csv_is_sanitized(data):
    with pytest.raises(InvalidImportError) as error:
        CSVImportParser().parse(data)
    assert error.value.errors and "00000000191" not in str(error.value)


@pytest.mark.parametrize("prefix", ["=", "+", "-", "@", "  ="])
def test_formulas(prefix):
    with pytest.raises(InvalidImportError) as error:
        CSVImportParser().parse(content(ROW.replace("Consumidor Exemplo", prefix + "formula")))
    assert error.value.errors[0].code == "formula_not_allowed"


@pytest.mark.parametrize(
    "second,code",
    [
        (ROW.replace("debt-001", "DEBT-001"), "duplicate_debt_reference"),
        (
            ROW.replace("debt-001", "debt-002").replace("Consumidor Exemplo", "Outro"),
            "conflicting_customer_name",
        ),
        (
            ROW.replace("debt-001", "debt-002").replace("00000000191", "00000000272"),
            "conflicting_contract_customer",
        ),
    ],
)
def test_internal_conflicts(second, code):
    with pytest.raises(InvalidImportError) as error:
        CSVImportParser().parse(content(ROW + "\n" + second))
    assert error.value.errors[0].line == 3 and error.value.errors[0].code == code


def test_repeated_customer_and_contract_allowed():
    assert (
        len(CSVImportParser().parse(content(ROW + "\n" + ROW.replace("debt-001", "debt-002")))) == 2
    )


def test_limits():
    with pytest.raises(ImportFailureError) as error:
        CSVImportParser(max_bytes=10).parse(content())
    assert error.value.status == 413
    with pytest.raises(InvalidImportError) as error:
        CSVImportParser(max_rows=1).parse(content(ROW + "\n" + ROW))
    assert error.value.errors[0].code == "too_many_rows"
    with pytest.raises(InvalidImportError) as error:
        CSVImportParser(max_errors=1).parse(content("bad\nbad"))
    assert error.value.truncated and len(error.value.errors) == 1


def batch():
    now = datetime.now(UTC)
    return ImportBatch(
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
        "import-001",
        "a" * 64,
        "v1",
        "v1",
        ImportStatus.COMPLETED,
        1,
        1,
        0,
        1,
        0,
        1,
        0,
        1,
        now,
        now,
    )


@pytest.mark.parametrize(
    "changes",
    [
        dict(total_rows=0),
        dict(debts_skipped=1),
        dict(actor_id=0),
        dict(customers_created=-1),
        dict(customers_reused=2),
        dict(contracts_reused=2),
        dict(status="COMPLETED"),
        dict(schema_version="v2"),
        dict(content_fingerprint="bad"),
        dict(fingerprint_key_version="!"),
        dict(completed_at=datetime.now(UTC) - timedelta(days=1)),
        dict(customers_created=0),
        dict(contracts_created=0),
        dict(total_rows=True),
    ],
)
def test_batch_invariants(changes):
    with pytest.raises(InvalidFinancialError):
        replace(batch(), **changes)


def test_batch_hides_secrets():
    assert "import-001" not in repr(batch()) and "a" * 64 not in repr(batch())


@pytest.mark.parametrize(
    "name,maximum",
    [
        ("IMPORT_MAX_FILE_BYTES", 2097152),
        ("IMPORT_MAX_ROWS", 1000),
        ("IMPORT_MAX_ERRORS", 100),
        ("IMPORT_MAX_FIELD_CHARS", 1024),
        ("IMPORT_RATE_LIMIT_ACTOR", 1000),
        ("IMPORT_RATE_LIMIT_TENANT", 10000),
        ("IMPORT_RATE_LIMIT_WINDOW_SECONDS", 86400),
    ],
)
@pytest.mark.parametrize("invalid", ["zero", "negative", "excess"])
def test_import_configuration_limits(name, maximum, invalid):
    from django.core.exceptions import ImproperlyConfigured

    from config.settings.imports import import_settings

    class Config:
        def int(self, key, default):
            return (
                {"zero": 0, "negative": -1, "excess": maximum + 1}[invalid]
                if key == name
                else default
            )

    with pytest.raises(ImproperlyConfigured):
        import_settings(Config())


def test_fingerprint_domain_separation_without_services(monkeypatch):
    import hashlib
    import hmac

    from modules.debts.infrastructure.security import import_fingerprinter
    from modules.tenancy.application.tenant_context import TenantContext

    key = bytes(range(32))
    tenant, portfolio = uuid4(), uuid4()
    monkeypatch.setattr(import_fingerprinter, "verify_key", lambda: (key, "v1"))
    digest, version = import_fingerprinter.fingerprint(TenantContext(tenant, 1), portfolio, b"test")
    expected = hmac.new(
        key,
        b"negocia-ai:portfolio-csv:v1\x00v1\x00" + tenant.bytes + portfolio.bytes + b"test",
        hashlib.sha256,
    ).hexdigest()
    assert digest == expected and version == "v1"


def test_no_context_rejected_without_database():
    from modules.debts.application.use_cases.import_portfolio import ImportPortfolio
    from modules.tenancy.domain.exceptions import TenantContextRequiredError

    with pytest.raises(TenantContextRequiredError):
        ImportPortfolio(None).execute(None, uuid4(), "key", "a" * 64, "v1", ())


@pytest.mark.parametrize("operation", ["get", "commit"])
def test_direct_repository_requires_actor_without_services(operation):
    from modules.debts.infrastructure.repositories.django_import_repository import (
        DjangoImportRepository,
    )
    from modules.tenancy.application.tenant_context import TenantContext

    context = TenantContext(uuid4())
    with pytest.raises(ImportFailureError) as error:
        if operation == "get":
            DjangoImportRepository().get(context, uuid4(), uuid4())
        else:
            DjangoImportRepository().commit(context, uuid4(), "key", "a" * 64, "v1", ())
    assert error.value.status == 403


def test_upload_limits_and_interruption(settings):
    from modules.debts.infrastructure.importers.upload import BoundedImportUploadHandler

    settings.IMPORT_MAX_FILE_BYTES = 4
    handler = BoundedImportUploadHandler()
    with pytest.raises(ImportFailureError):
        handler.handle_raw_input(None, {}, 65541, b"boundary")
    handler.handle_raw_input(None, {}, 4, b"boundary")
    handler.new_file(
        field_name="file", file_name="test.csv", content_type="text/csv", content_length=4
    )
    with pytest.raises(ImportFailureError):
        handler.receive_data_chunk(b"12345", 0)
    assert handler.buffer.closed
    handler.upload_interrupted()
    handler = BoundedImportUploadHandler()
    handler.upload_interrupted()


@pytest.mark.parametrize("mode", ["missing_url", "redis_error"])
def test_rate_limiter_fails_closed_without_network(settings, monkeypatch, mode):
    from redis.exceptions import RedisError

    from modules.debts.infrastructure.security.import_rate_limiter import RedisImportRateLimiter

    settings.LOGIN_REDIS_URL = "" if mode == "missing_url" else "redis://unused"

    def unavailable(*args, **kwargs):
        raise RedisError("synthetic")

    monkeypatch.setattr(
        "modules.debts.infrastructure.security.import_rate_limiter.Redis.from_url", unavailable
    )
    with pytest.raises(ImportFailureError) as error:
        RedisImportRateLimiter().consume_import(1, str(uuid4()))
    assert error.value.status == 503
