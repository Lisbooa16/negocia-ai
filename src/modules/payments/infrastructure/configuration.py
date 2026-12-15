from modules.payments.domain.contracts import Capabilities, GatewayError, GatewayFailure
from modules.payments.domain.contracts import FinancialConfiguration as Configuration
from modules.payments.infrastructure.django.models import FinancialConfiguration


def configuration(row: FinancialConfiguration) -> Configuration:
    try:
        result = Configuration(
            row.id,
            row.tenant_id,
            row.creditor_id,
            row.version,
            row.provider,
            row.account,
            Capabilities(**row.capabilities),
            row.operational,
            row.credential_reference,
            row.webhook_secret_reference,
            row.expiration_seconds,
        )
        result.validate(row.tenant_id, row.creditor_id)
        return result
    except (TypeError, ValueError):
        raise GatewayError(GatewayFailure.CONFIGURATION) from None
