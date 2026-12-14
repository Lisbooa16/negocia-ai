"""Only unavailable adapters ship. Providers require official contracts and approval."""

from modules.payments.domain.contracts import (
    ChargeQuery,
    ChargeResult,
    CreateChargeCommand,
    GatewayError,
    GatewayFailure,
)


class UnavailablePaymentGateway:
    def create_charge(self, command: CreateChargeCommand) -> ChargeResult:
        raise GatewayError(GatewayFailure.UNAVAILABLE)

    def get_charge(self, query: ChargeQuery) -> ChargeResult | None:
        raise GatewayError(GatewayFailure.UNAVAILABLE)
