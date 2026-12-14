from django.db import connection

from modules.payments.domain.contracts import PaymentError
from modules.payments.infrastructure.django.models import SettlementHold


def settlement_pending(tenant_id, debt_id):
    if not connection.in_atomic_block:
        raise PaymentError("settlement_check_requires_transaction")
    # No release operation exists until an approved debt-balance reconciliation contract.
    return SettlementHold.objects.filter(tenant_id=tenant_id, debt_id=debt_id).exists()
