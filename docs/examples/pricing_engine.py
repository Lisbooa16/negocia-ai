# Exemplo sintético reproduzível; não estabelece autorização ou atualidade.
import sys
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from modules.negotiation.domain.discount_calculator import DiscountCalculation, DiscountCalculator
from modules.negotiation.domain.payment_calculator import PaymentCalculator, PaymentPlan
from modules.negotiation.domain.payment_schedule import PaymentSchedule, PaymentScheduler
from modules.negotiation.domain.pricing_validator import FinancialAcceptance, PricingValidator
from modules.policy.domain.payment_terms import PaymentMode
from modules.policy.domain.policy import NegotiationPolicy
from modules.policy.domain.policy_candidate import (
    CandidateSearchStatus,
    PolicyCandidate,
    PolicyCandidateSet,
    PolicyScope,
)
from modules.policy.domain.policy_resolver import PolicyResolver
from modules.policy.domain.policy_terms import PolicyTerms
from modules.policy.domain.policy_version import NegotiationPolicyVersion, PolicyVersionStatus
from modules.policy.domain.selection_context import PolicySelectionContext
from modules.policy.domain.selection_criteria import SelectionCriteria
from modules.shared.domain.currency import Currency


def main() -> None:
    tenant, creditor, portfolio, debt, policy_id, version_id = (UUID(int=i) for i in range(1, 7))
    created = datetime(2028, 1, 1, tzinfo=UTC)
    published = datetime(2028, 1, 2, tzinfo=UTC)
    as_of = datetime(2028, 1, 31, 12, tzinfo=UTC)
    context = PolicySelectionContext(
        tenant,
        debt,
        creditor,
        portfolio,
        Decimal("5000"),
        Currency.BRL,
        1,
        date(2028, 1, 1),
        date(2028, 1, 31),
        as_of,
    )
    policy = NegotiationPolicy(
        policy_id, tenant, creditor, None, "synthetic", "Synthetic", True, created, published
    )
    terms = PolicyTerms(
        Decimal("0"),
        Decimal("52"),
        Decimal("99.99"),
        24,
        Decimal("50"),
        Decimal("0"),
        15,
        48,
        Currency.BRL,
    )
    version = NegotiationPolicyVersion(
        version_id,
        tenant,
        policy_id,
        1,
        PolicyVersionStatus.PUBLISHED,
        terms,
        SelectionCriteria(),
        100,
        published,
        None,
        1,
        created,
        published,
    )
    candidate = PolicyCandidate(policy, version, PolicyScope.CREDITOR)
    resolution = PolicyResolver().resolve(
        PolicyCandidateSet(context, (candidate,), CandidateSearchStatus.FOUND)
    )
    discount = DiscountCalculator().initial(resolution)
    assert isinstance(discount, DiscountCalculation)
    plan = PaymentCalculator().calculate(discount, PaymentMode.INSTALLMENTS, 12)
    assert isinstance(plan, PaymentPlan)
    schedule = PaymentScheduler().generate(plan, date(2028, 1, 31))
    assert isinstance(schedule, PaymentSchedule)
    result = PricingValidator().validate(resolution, discount, plan, schedule)
    assert isinstance(result, FinancialAcceptance)
    assert result.discount.net.cents == 240000
    assert tuple(p.cents for p in result.plan.installments) == (20000,) * 12
    assert result.schedule.items[1].due_date == date(2028, 2, 29)
    assert result.schedule.items[2].due_date == date(2028, 3, 31)
    print("Pricing example: financially accepted; no offer created.")


if __name__ == "__main__":
    main()
