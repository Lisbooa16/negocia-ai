"""Deterministic in-memory provider ONLY for tests; never imported by src."""

from dataclasses import replace

from modules.payments.domain.contracts import ChargeStatus, GatewayError, GatewayFailure
from tests.unit.payments.test_contracts import result


class FakePaymentGateway:
    def __init__(self, mode="success"):
        self.mode = mode
        self.charges = {}
        self.calls = []
        self.events = ()

    def create_charge(self, command):
        self.calls.append(command)
        if command.idempotency_key in self.charges:
            return self.charges[command.idempotency_key]
        if self.mode == "reject":
            raise GatewayError(GatewayFailure.REJECTED)
        if self.mode == "timeout_before":
            raise GatewayError(GatewayFailure.AMBIGUOUS)
        if self.mode == "unavailable":
            raise GatewayError(GatewayFailure.UNAVAILABLE)
        response = result(command)
        if self.mode == "expired":
            response = replace(response, status=ChargeStatus.EXPIRED)
        if self.mode == "wrong_account":
            response = replace(response, account="wrong")
        if self.mode == "malformed":
            response = replace(response, pix_copy_paste="")
        self.charges[command.idempotency_key] = response
        if self.mode in {"timeout_after", "lost_response"}:
            raise GatewayError(GatewayFailure.AMBIGUOUS)
        return response

    def get_charge(self, query):
        return self.charges.get(query.idempotency_key)

    def transactions(self, query):
        return self.events
