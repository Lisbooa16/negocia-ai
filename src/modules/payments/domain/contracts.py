"""Provider-neutral financial boundaries. No provider API or signing scheme is assumed."""

from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from enum import StrEnum
from re import fullmatch
from uuid import UUID

from modules.shared.domain.money import Money


class PaymentError(Exception):
    def __init__(self, code: str = "payment_unavailable", status: int = 503):
        self.code, self.status = code, status
        super().__init__(code)


class GatewayFailure(StrEnum):
    REJECTED = "REJECTED"
    CONFIGURATION = "CONFIGURATION"
    AUTHENTICATION = "AUTHENTICATION"
    TRANSIENT = "TRANSIENT"
    RATE_LIMIT = "RATE_LIMIT"
    UNAVAILABLE = "UNAVAILABLE"
    INVALID_RESPONSE = "INVALID_RESPONSE"
    AMBIGUOUS = "AMBIGUOUS"
    INTEGRITY = "INTEGRITY"


class GatewayError(PaymentError):
    def __init__(self, kind: GatewayFailure):
        self.kind = kind
        super().__init__(f"gateway_{kind.value.lower()}")


class ChargeStatus(StrEnum):
    CREATING = "CREATING"
    PENDING = "PENDING"
    UNKNOWN = "UNKNOWN"
    CONFIRMED = "CONFIRMED"
    EXPIRED = "EXPIRED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


def transition(before: ChargeStatus, after: ChargeStatus) -> ChargeStatus:
    if not isinstance(before, ChargeStatus) or not isinstance(after, ChargeStatus):
        raise PaymentError("invalid_charge_state")
    allowed = {
        ChargeStatus.CREATING: set(ChargeStatus),
        ChargeStatus.UNKNOWN: set(ChargeStatus) - {ChargeStatus.CREATING},
        ChargeStatus.PENDING: {
            ChargeStatus.PENDING,
            ChargeStatus.UNKNOWN,
            ChargeStatus.CONFIRMED,
            ChargeStatus.EXPIRED,
            ChargeStatus.CANCELLED,
        },
        ChargeStatus.CONFIRMED: {ChargeStatus.CONFIRMED},
        ChargeStatus.EXPIRED: {ChargeStatus.EXPIRED, ChargeStatus.CONFIRMED},
        ChargeStatus.CANCELLED: {ChargeStatus.CANCELLED, ChargeStatus.CONFIRMED},
        ChargeStatus.FAILED: {ChargeStatus.FAILED, ChargeStatus.CONFIRMED},
    }
    if after not in allowed[before]:
        raise PaymentError("invalid_charge_transition", 409)
    return after


@dataclass(frozen=True, slots=True)
class PaymentCharge:
    id: UUID
    tenant_id: UUID
    customer_id: UUID
    creditor_id: UUID
    debt_id: UUID
    agreement_id: UUID
    installment_id: UUID
    configuration_id: UUID
    amount: Money = field(repr=False)
    status: ChargeStatus
    version: int
    created_at: datetime
    updated_at: datetime

    def __post_init__(self) -> None:
        if (
            any(
                type(getattr(self, name)) is not UUID
                for name in (
                    "id",
                    "tenant_id",
                    "customer_id",
                    "creditor_id",
                    "debt_id",
                    "agreement_id",
                    "installment_id",
                    "configuration_id",
                )
            )
            or type(self.amount) is not Money
            or self.amount.cents <= 0
            or not isinstance(self.status, ChargeStatus)
            or type(self.version) is not int
            or self.version < 1
        ):
            raise PaymentError("invalid_charge")
        instant(self.created_at)
        instant(self.updated_at)
        if self.updated_at < self.created_at:
            raise PaymentError("invalid_charge_clock")

    def advance(self, target: ChargeStatus, expected: int, now: datetime) -> "PaymentCharge":
        instant(now)
        if type(expected) is not int or self.version != expected:
            raise PaymentError("charge_version_conflict", 409)
        if now < self.updated_at:
            raise PaymentError("invalid_charge_clock")
        return replace(
            self, status=transition(self.status, target), version=self.version + 1, updated_at=now
        )


def identifier(value: str) -> None:
    if type(value) is not str or not fullmatch(r"[A-Za-z0-9_.:-]{1,160}", value):
        raise PaymentError("invalid_provider_identifier")


def instant(value: datetime) -> None:
    if type(value) is not datetime or value.tzinfo is None or value.utcoffset() != timedelta(0):
        raise PaymentError("invalid_payment_clock")


@dataclass(frozen=True, slots=True)
class Capabilities:
    idempotent_create: bool
    reference_query: bool
    authenticated_webhook: bool
    transaction_query: bool
    stable_transaction_id: bool
    account_scope: bool
    documented_expiration: bool
    documented_retries: bool

    def require(self) -> None:
        if any(getattr(self, name) is not True for name in self.__dataclass_fields__):
            raise GatewayError(GatewayFailure.CONFIGURATION)


@dataclass(frozen=True, slots=True)
class FinancialConfiguration:
    id: UUID
    tenant_id: UUID
    creditor_id: UUID
    version: int
    provider: str
    account: str = field(repr=False)
    capabilities: Capabilities
    operational: bool
    credential_reference: str = field(repr=False)
    webhook_secret_reference: str = field(repr=False)
    expiration_seconds: int

    def validate(self, tenant_id: UUID, creditor_id: UUID) -> None:
        if (self.tenant_id, self.creditor_id) != (tenant_id, creditor_id):
            raise GatewayError(GatewayFailure.INTEGRITY)
        if (
            any(type(v) is not UUID for v in (self.id, self.tenant_id, self.creditor_id))
            or type(self.version) is not int
            or self.version < 1
            or self.operational is not True
            or type(self.expiration_seconds) is not int
            or not 60 <= self.expiration_seconds <= 86400
        ):
            raise GatewayError(GatewayFailure.CONFIGURATION)
        for value in (
            self.provider,
            self.account,
            self.credential_reference,
            self.webhook_secret_reference,
        ):
            identifier(value)
        for reference in (self.credential_reference, self.webhook_secret_reference):
            if not fullmatch(r"env:[A-Z][A-Z0-9_]{1,100}", reference):
                raise GatewayError(GatewayFailure.CONFIGURATION)
        if type(self.capabilities) is not Capabilities:
            raise GatewayError(GatewayFailure.CONFIGURATION)
        self.capabilities.require()


@dataclass(frozen=True, slots=True)
class CreateChargeCommand:
    charge_id: UUID
    external_reference: str
    idempotency_key: str
    configuration: FinancialConfiguration
    amount: Money = field(repr=False)
    expires_at: datetime

    def __post_init__(self) -> None:
        if (
            type(self.charge_id) is not UUID
            or type(self.configuration) is not FinancialConfiguration
        ):
            raise PaymentError("invalid_charge_command")
        self.configuration.validate(self.configuration.tenant_id, self.configuration.creditor_id)
        identifier(self.external_reference)
        identifier(self.idempotency_key)
        instant(self.expires_at)
        if type(self.amount) is not Money or self.amount.cents <= 0:
            raise PaymentError("invalid_charge_amount")


@dataclass(frozen=True, slots=True)
class ChargeQuery:
    external_reference: str
    idempotency_key: str
    configuration: FinancialConfiguration


@dataclass(frozen=True, slots=True)
class ChargeResult:
    external_id: str
    external_reference: str
    account: str = field(repr=False)
    status: ChargeStatus
    amount: Money = field(repr=False)
    expires_at: datetime
    observed_at: datetime
    pix_copy_paste: str = field(default="", repr=False)
    qr_code: str = field(default="", repr=False)

    def validate(self, command: CreateChargeCommand) -> None:
        identifier(self.external_id)
        instant(self.expires_at)
        instant(self.observed_at)
        if (
            self.external_reference != command.external_reference
            or self.account != command.configuration.account
            or self.amount != command.amount
            or not isinstance(self.status, ChargeStatus)
            or self.status in {ChargeStatus.CREATING, ChargeStatus.UNKNOWN}
            or self.expires_at > command.expires_at
            or (self.observed_at >= self.expires_at and self.status is ChargeStatus.PENDING)
            or type(self.pix_copy_paste) is not str
            or len(self.pix_copy_paste) > 4096
            or type(self.qr_code) is not str
            or len(self.qr_code) > 16384
            or (self.qr_code and not self.qr_code.startswith("data:image/png;base64,"))
            or (self.status is ChargeStatus.PENDING and not self.pix_copy_paste)
        ):
            raise GatewayError(GatewayFailure.INVALID_RESPONSE)


class EventKind(StrEnum):
    CONFIRMED = "CONFIRMED"
    REVERSED = "REVERSED"
    PENDING = "PENDING"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"


@dataclass(frozen=True, slots=True)
class VerifiedEvent:
    configuration_id: UUID
    external_event_id: str
    external_transaction_id: str
    external_charge_id: str
    external_reference: str
    account: str = field(repr=False)
    kind: EventKind
    amount_cents: int = field(repr=False)
    currency: str
    occurred_at: datetime
    evidence_reference: str

    def __post_init__(self) -> None:
        if type(self.configuration_id) is not UUID or not isinstance(self.kind, EventKind):
            raise PaymentError("invalid_payment_evidence", 400)
        for value in (
            self.external_event_id,
            self.external_charge_id,
            self.external_reference,
            self.account,
            self.evidence_reference,
        ):
            identifier(value)
        if self.kind in {EventKind.CONFIRMED, EventKind.REVERSED}:
            identifier(self.external_transaction_id)
        if type(self.amount_cents) is not int or not 0 < self.amount_cents <= 999999999999999999:
            raise PaymentError("invalid_payment_amount", 400)
        if type(self.currency) is not str or not fullmatch(r"[A-Z]{3}", self.currency):
            raise PaymentError("invalid_payment_currency", 400)
        instant(self.occurred_at)


@dataclass(frozen=True, slots=True)
class TolerancePolicy:
    id: UUID
    version: UUID
    tenant_id: UUID
    agreement_id: UUID
    approved_by: str
    effective_from: date
    effective_until: date
    grace_days: int
    inclusive: bool

    def overdue(self, due: date, business_date: date) -> bool:
        if (
            any(
                type(v) is not UUID
                for v in (self.id, self.version, self.tenant_id, self.agreement_id)
            )
            or any(
                type(v) is not date
                for v in (due, business_date, self.effective_from, self.effective_until)
            )
            or self.effective_from > self.effective_until
            or not self.effective_from <= business_date <= self.effective_until
            or type(self.grace_days) is not int
            or not 0 <= self.grace_days <= 365
            or type(self.inclusive) is not bool
        ):
            raise PaymentError("tolerance_policy_unavailable")
        identifier(self.approved_by)
        boundary = due + timedelta(days=self.grace_days)
        return business_date >= boundary if self.inclusive else business_date > boundary
