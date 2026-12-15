from collections.abc import Mapping
from typing import Protocol

from modules.payments.domain.contracts import (
    ChargeQuery,
    ChargeResult,
    CreateChargeCommand,
    FinancialConfiguration,
    VerifiedEvent,
)


class PaymentGateway(Protocol):
    def create_charge(self, command: CreateChargeCommand) -> ChargeResult: ...

    def get_charge(self, query: ChargeQuery) -> ChargeResult | None:
        """None means authoritative absence within this exact account and reference."""
        ...


class PaymentWebhookVerifier(Protocol):
    def verify(
        self, body: bytes, headers: Mapping[str, str], configuration: FinancialConfiguration
    ) -> VerifiedEvent: ...


class PaymentTransactionReader(Protocol):
    def transactions(self, query: ChargeQuery) -> tuple[VerifiedEvent, ...]: ...
