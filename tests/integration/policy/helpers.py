from dataclasses import asdict
from uuid import uuid4

from modules.policy.application.use_cases.create_policy import CreatePolicy
from modules.policy.domain.selection_criteria import SelectionCriteria
from modules.policy.infrastructure.repositories.django_policy_repository import (
    DjangoPolicyRepository,
)
from modules.tenancy.application.tenant_context import TenantContext
from tests.integration.debts.portfolio_helpers import create as portfolio
from tests.integration.debts.portfolio_helpers import creditor as creditor
from tests.unit.policy.helpers import terms

__all__ = ["create", "creditor", "payload", "portfolio", "url"]


def create(tenant, actor, parent, grouping=None, reference="policy-001"):
    return CreatePolicy(DjangoPolicyRepository()).execute(
        TenantContext(tenant.id, actor.pk),
        creditor_id=parent.id,
        portfolio_id=grouping.id if grouping else None,
        external_reference=reference,
        name="Política Exemplo",
        terms=terms(),
        criteria=SelectionCriteria(),
        priority=100,
    )


def payload(parent, grouping=None):
    data = asdict(terms())
    for key in (
        "discount_min_pct",
        "discount_initial_pct",
        "discount_max_pct",
        "min_installment_amount",
        "min_down_payment_pct",
    ):
        data[key] = str(data[key])
    return dict(
        creditor_id=str(parent.id),
        portfolio_id=str(grouping.id) if grouping else None,
        external_reference=uuid4().hex,
        name="Política Exemplo",
        terms=data,
        criteria={},
        priority=100,
    )


def url(tenant, row=None):
    return f"/api/v1/tenants/{tenant.id}/policies/" + (f"{row.id}/" if row else "")
