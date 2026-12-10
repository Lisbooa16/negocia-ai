import csv
import io
import re
import unicodedata
from datetime import date
from decimal import Decimal
from typing import Any

from modules.debts.domain.contract import technical_reference
from modules.debts.domain.cpf import CPF
from modules.debts.domain.customer import normalize_name
from modules.debts.domain.import_errors import (
    ImportErrorDetail,
    ImportFailureError,
    InvalidImportError,
)
from modules.debts.domain.import_row import CSV_HEADER, ImportRow
from modules.debts.domain.monetary_amount import monetary_amount


class CSVImportParser:
    def __init__(self, max_bytes=2097152, max_rows=1000, max_errors=100, max_field=1024):
        self.max_bytes, self.max_rows = max_bytes, max_rows
        self.max_errors, self.max_field = max_errors, max_field

    def parse(self, content: bytes) -> tuple[ImportRow, ...]:
        if len(content) > self.max_bytes:
            raise ImportFailureError("file_too_large", 413)
        errors = []

        def fail(line, field, code):
            errors.append(ImportErrorDetail(line, field, code))
            if len(errors) >= self.max_errors:
                raise InvalidImportError(tuple(errors), truncated=True)

        try:
            text = content.decode("utf-8-sig")
        except UnicodeError:
            raise InvalidImportError((ImportErrorDetail(1, "file", "invalid_encoding"),)) from None
        reader = csv.reader(self.bounded_lines(text), strict=True)
        rows = []
        names: dict[str, str] = {}
        contracts: dict[str, str] = {}
        debts: set[str] = set()
        try:
            if next(reader, None) != list(CSV_HEADER):
                raise InvalidImportError((ImportErrorDetail(1, "file", "invalid_header"),))
            count = 0
            while True:
                line = reader.line_num + 1
                values = next(reader, None)
                if values is None:
                    break
                count += 1
                if count > self.max_rows:
                    fail(line, "file", "too_many_rows")
                    break
                if len(values) != len(CSV_HEADER):
                    fail(line, "file", "invalid_columns")
                    continue
                before = len(errors)
                for name, value in zip(CSV_HEADER, values, strict=True):
                    if len(value) > self.max_field:
                        fail(line, name, "field_too_large")
                    elif any(unicodedata.category(c) in {"Cc", "Cf", "Cs"} for c in value):
                        fail(line, name, "invalid_characters")
                    elif value.lstrip().startswith(("=", "+", "-", "@")):
                        fail(line, name, "formula_not_allowed")
                if len(errors) != before:
                    continue
                parsed: dict[str, Any] = {}
                validators = {
                    "cpf": (CPF.from_value, "invalid_cpf"),
                    "full_name": (normalize_name, "invalid_name"),
                    "contract_reference": (technical_reference, "invalid_reference"),
                    "debt_reference": (technical_reference, "invalid_reference"),
                    "original_amount": (self.amount, "invalid_amount"),
                    "outstanding_amount": (self.amount, "invalid_amount"),
                    "due_date": (self.day, "invalid_date"),
                }
                for name, value in zip(CSV_HEADER, values, strict=True):
                    validate, code = validators[name]
                    try:
                        parsed[name] = validate(value)
                    except ValueError:
                        fail(line, name, code)
                if len(errors) != before:
                    continue
                row = ImportRow(line=line, **parsed)
                cpf = row.cpf.digits
                if cpf in names and names[cpf] != row.full_name:
                    fail(line, "full_name", "conflicting_customer_name")
                if row.contract_reference in contracts and contracts[row.contract_reference] != cpf:
                    fail(line, "contract_reference", "conflicting_contract_customer")
                if row.debt_reference in debts:
                    fail(line, "debt_reference", "duplicate_debt_reference")
                names[cpf], contracts[row.contract_reference] = row.full_name, cpf
                debts.add(row.debt_reference)
                rows.append(row)
        except csv.Error:
            fail(max(2, reader.line_num), "file", "malformed_csv")
        if errors:
            raise InvalidImportError(tuple(errors))
        if not rows:
            raise InvalidImportError((ImportErrorDetail(2, "file", "no_records"),))
        return tuple(rows)

    def bounded_lines(self, text):
        # Bound encoded field tokens before csv.reader allocates decoded cells.
        # A quoted field can contain at most two source quotes per decoded char.
        for line, value in enumerate(io.StringIO(text, newline=""), start=1):
            quoted = False
            field_start = True
            width = 0
            index = 0
            while index < len(value):
                char = value[index]
                if char in "\r\n" and quoted:
                    raise InvalidImportError(
                        (ImportErrorDetail(line, "file", "invalid_characters"),)
                    )
                if char == '"' and (quoted or field_start):
                    if quoted and value[index + 1 : index + 2] == '"':
                        width += 1
                        index += 1
                    else:
                        quoted = not quoted
                if char == "," and not quoted:
                    width = 0
                    field_start = True
                else:
                    width += 1
                    field_start = False
                if width > 2 * self.max_field + 4:
                    raise InvalidImportError((ImportErrorDetail(line, "file", "field_too_large"),))
                index += 1
            yield value

    @staticmethod
    def amount(value: str) -> Decimal:
        if not re.fullmatch(r"[0-9]{1,16}(?:\.[0-9]{1,2})?", value):
            raise ValueError("Invalid amount")
        return monetary_amount(Decimal(value), positive=True)

    @staticmethod
    def day(value: str) -> date:
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise ValueError("Invalid date")
        return date.fromisoformat(value)
