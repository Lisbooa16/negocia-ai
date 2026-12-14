"""Closed, versioned contractual terms. No client supplied financial information."""

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
from uuid import UUID

from modules.negotiation.domain.session import NegotiationError, utc
from modules.shared.domain.currency import Currency
from modules.shared.domain.exact_arithmetic import exact_difference
from modules.shared.domain.money import Money

CONSENT_TEXT = "Confirmo expressamente a proposta e o cronograma apresentados nestes termos."


@dataclass(frozen=True, slots=True)
class AcceptedPayment:
    sequence: int
    kind: str
    index: int | None
    amount: Decimal = field(repr=False)
    due_date: date

    def __post_init__(self) -> None:
        if type(self.sequence) is not int or not 1 <= self.sequence <= 25:
            raise NegotiationError("invalid_terms", 503)
        if self.kind not in {"CASH", "DOWN_PAYMENT", "INSTALLMENT"}:
            raise NegotiationError("invalid_terms", 503)
        if type(self.due_date) is not date or Money(self.amount, Currency.BRL).cents <= 0:
            raise NegotiationError("invalid_terms", 503)
        if self.kind == "INSTALLMENT":
            if type(self.index) is not int or not 1 <= self.index <= 24:
                raise NegotiationError("invalid_terms", 503)
        elif self.index is not None:
            raise NegotiationError("invalid_terms", 503)


@dataclass(frozen=True, slots=True, repr=False)
class AgreementTerms:
    tenant_id: UUID
    customer_id: UUID
    creditor_id: UUID
    creditor_name: str
    debt_id: UUID
    debt_reference: str
    session_id: UUID
    session_version: int
    revision_id: UUID
    option_id: UUID
    policy_id: UUID
    policy_version_id: UUID
    balance_version: int
    original_amount: Decimal
    discount_base: Decimal
    discount_pct: Decimal
    discount_amount: Decimal
    exact_total: Decimal
    payable_total: Decimal
    conversion_adjustment: Decimal
    mode: str
    down_payment: Decimal
    payments: tuple[AcceptedPayment, ...]
    expires_at: datetime
    consent_text: str = CONSENT_TEXT
    schema_version: int = 1

    def __post_init__(self) -> None:
        for name in (
            "tenant_id",
            "customer_id",
            "creditor_id",
            "debt_id",
            "session_id",
            "revision_id",
            "option_id",
            "policy_id",
            "policy_version_id",
        ):
            if type(getattr(self, name)) is not UUID:
                raise NegotiationError("invalid_terms", 503)
        if any(type(x) is not int or x < 1 for x in (self.session_version, self.balance_version)):
            raise NegotiationError("invalid_terms", 503)
        if type(self.schema_version) is not int or self.schema_version != 1:
            raise NegotiationError("invalid_terms", 503)
        utc(self.expires_at)
        for text in (self.creditor_name, self.debt_reference, self.consent_text):
            if type(text) is not str or not text or len(text) > 1000:
                raise NegotiationError("invalid_terms", 503)
        for value in (
            self.original_amount,
            self.discount_base,
            self.discount_pct,
            self.discount_amount,
            self.exact_total,
            self.payable_total,
            self.down_payment,
        ):
            Money(value, Currency.BRL)
        if (
            not isinstance(self.conversion_adjustment, Decimal)
            or not self.conversion_adjustment.is_finite()
            or exact_difference(self.payable_total, self.exact_total) != self.conversion_adjustment
            or exact_difference(self.discount_base, self.exact_total) != self.discount_amount
            or not 0 <= self.discount_pct < 100
        ):
            raise NegotiationError("invalid_terms", 503)
        if type(self.payments) is not tuple or not 1 <= len(self.payments) <= 25:
            raise NegotiationError("invalid_terms", 503)
        for sequence, payment in enumerate(self.payments, 1):
            if type(payment) is not AcceptedPayment or payment.sequence != sequence:
                raise NegotiationError("invalid_terms", 503)
            payment.__post_init__()
        if (
            sum(Money(p.amount, Currency.BRL).cents for p in self.payments)
            != Money(self.payable_total, Currency.BRL).cents
        ):
            raise NegotiationError("invalid_terms", 503)
        if any(
            a.due_date >= b.due_date for a, b in zip(self.payments, self.payments[1:], strict=False)
        ):
            raise NegotiationError("invalid_terms", 503)
        if self.mode == "CASH":
            if len(self.payments) != 1 or self.payments[0].kind != "CASH" or self.down_payment != 0:
                raise NegotiationError("invalid_terms", 503)
        elif self.mode == "INSTALLMENTS":
            entries = tuple(p for p in self.payments if p.kind == "DOWN_PAYMENT")
            residual = tuple(p for p in self.payments if p.kind == "INSTALLMENT")
            if (
                len(entries) != int(self.down_payment > 0)
                or (
                    entries and (entries[0].sequence != 1 or entries[0].amount != self.down_payment)
                )
                or not 2 <= len(residual) <= 24
                or len(entries) + len(residual) != len(self.payments)
                or tuple(p.index for p in residual) != tuple(range(1, len(residual) + 1))
            ):
                raise NegotiationError("invalid_terms", 503)
        else:
            raise NegotiationError("invalid_terms", 503)

    def payload(self) -> dict[str, object]:
        def encode(value: object) -> object:
            if isinstance(value, Decimal):
                return format(value, "f")
            if isinstance(value, UUID):
                return str(value)
            if isinstance(value, (date, datetime)):
                return value.isoformat()
            if isinstance(value, dict):
                return {k: encode(v) for k, v in value.items()}
            if isinstance(value, tuple):
                return [encode(v) for v in value]
            return value

        return {key: encode(value) for key, value in asdict(self).items()}

    def canonical(self) -> bytes:
        self.__post_init__()
        return json.dumps(
            self.payload(),
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")

    def digest(self) -> str:
        return sha256(self.canonical()).hexdigest()

    @classmethod
    def restore(cls, payload: object) -> "AgreementTerms":
        try:
            if type(payload) is not dict or set(payload) != set(cls.__dataclass_fields__):
                raise ValueError()
            values = dict(payload)
            for key in (
                "tenant_id",
                "customer_id",
                "creditor_id",
                "debt_id",
                "session_id",
                "revision_id",
                "option_id",
                "policy_id",
                "policy_version_id",
            ):
                values[key] = UUID(values[key])
            for key in (
                "original_amount",
                "discount_base",
                "discount_pct",
                "discount_amount",
                "exact_total",
                "payable_total",
                "conversion_adjustment",
                "down_payment",
            ):
                if type(values[key]) is not str:
                    raise ValueError()
                values[key] = Decimal(values[key])
            values["expires_at"] = datetime.fromisoformat(values["expires_at"])
            if type(values["payments"]) is not list or len(values["payments"]) > 25:
                raise ValueError()
            payments = []
            for item in values["payments"]:
                if type(item) is not dict or set(item) != set(AcceptedPayment.__dataclass_fields__):
                    raise ValueError()
                if type(item["amount"]) is not str:
                    raise ValueError()
                payments.append(
                    AcceptedPayment(
                        **{
                            **item,
                            "amount": Decimal(item["amount"]),
                            "due_date": date.fromisoformat(item["due_date"]),
                        }
                    )
                )
            values["payments"] = tuple(payments)
            return cls(**values)
        except (ValueError, TypeError, KeyError, ArithmeticError):
            raise NegotiationError("agreement_state_unavailable", 503) from None


@dataclass(frozen=True, slots=True)
class AcceptOfferCommand:
    session_id: UUID
    expected_session_version: int
    offer_revision_id: UUID
    offer_option_id: UUID
    terms_schema_version: int
    terms_hash: str
    accepted: bool
    idempotency_key: UUID

    def __post_init__(self) -> None:
        if any(
            type(v) is not UUID
            for v in (
                self.session_id,
                self.offer_revision_id,
                self.offer_option_id,
                self.idempotency_key,
            )
        ):
            raise NegotiationError("invalid_request", 400)
        if (
            type(self.expected_session_version) is not int
            or self.expected_session_version < 1
            or type(self.terms_schema_version) is not int
            or self.terms_schema_version != 1
            or self.accepted is not True
            or type(self.terms_hash) is not str
            or re.fullmatch(r"[0-9a-f]{64}", self.terms_hash) is None
        ):
            raise NegotiationError("invalid_request", 400)

    def intent(self) -> str:
        self.__post_init__()
        return sha256(
            json.dumps(
                {
                    k: str(v) if isinstance(v, UUID) else v
                    for k, v in asdict(self).items()
                    if k != "idempotency_key"
                },
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()
