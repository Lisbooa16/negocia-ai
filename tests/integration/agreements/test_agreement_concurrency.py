from dataclasses import replace
from decimal import Decimal
from uuid import uuid4

import pytest
from django.db import transaction

from modules.agreements.infrastructure.django.models import (
    Agreement,
    Consent,
    Installment,
    OutboxEvent,
)
from modules.consumer_access.domain.entities import ConsumerAccessError
from modules.consumer_access.infrastructure.store import DjangoConsumerAccessStore
from modules.negotiation.domain.session import NegotiationError
from modules.negotiation.infrastructure.sessions import DjangoSessionRepository
from modules.tenancy.infrastructure.django.models import Tenant
from tests.integration.agreements.test_formalization import setup
from tests.integration.consumer_access.conftest import SyntheticAuthority
from tests.integration.negotiation.test_ordered_races import locked_race
from tests.integration.negotiation.test_sessions import context

pytestmark = pytest.mark.django_db(transaction=True)


def attempt(call):
    try:
        return call()
    except (NegotiationError, ConsumerAccessError) as error:
        return error.code


@pytest.mark.parametrize("same_key", [True, False])
@pytest.mark.parametrize("new_credential", [True, False])
def test_concurrent_formalization_one_commit(world, same_key, new_credential):
    repo, actor, cmd, debt, *_ = setup(world)
    renewed = context(debt.tenant, debt.contract.customer) if new_credential else actor
    other = cmd if same_key else replace(cmd, idempotency_key=uuid4())
    first, second = locked_race(
        debt.tenant,
        lambda: repo.accept(actor, cmd),
        lambda: attempt(lambda: repo.accept(renewed, other)),
        first_is_counter=False,
    )
    assert first["replayed"] is False
    if same_key:
        assert second["replayed"] and second["id"] == first["id"]
    else:
        assert isinstance(second, str)
    assert Agreement.objects.count() == Consent.objects.count() == OutboxEvent.objects.count() == 1
    assert Installment.objects.count() == len(first["receipt"]["terms"]["payments"])


@pytest.mark.parametrize("winner", ["accept", "change"])
@pytest.mark.parametrize("change", ["grant", "verification", "tenant", "policy", "close"])
def test_security_and_close_both_lock_orders(world, winner, change):
    repo, actor, cmd, debt, _, root, _ = setup(world)
    tenant = debt.tenant

    def modify():
        if change == "tenant":
            tenant.status = "SUSPENDED"
            tenant.save()
        elif change == "policy":
            with transaction.atomic():
                Tenant.objects.select_for_update().get(id=tenant.id)
                root.enabled = False
                root.save()
        elif change == "close":
            return attempt(
                lambda: DjangoSessionRepository().close(
                    actor, cmd.session_id, cmd.expected_session_version, uuid4()
                )
            )
        else:
            DjangoConsumerAccessStore(SyntheticAuthority()).revoke(
                tenant.id,
                actor.principal.grant_id if change == "grant" else actor.principal.verification_id,
                change,
            )

    def accept():
        return attempt(lambda: repo.accept(actor, cmd))

    first, second = locked_race(
        tenant,
        accept if winner == "accept" else modify,
        modify if winner == "accept" else accept,
        first_is_counter=False,
    )
    assert Agreement.objects.count() == (1 if winner == "accept" else 0)
    if winner == "change":
        assert isinstance(second, str)
    else:
        assert first["replayed"] is False


@pytest.mark.parametrize("winner", ["accept", "change"])
@pytest.mark.parametrize("change", ["balance", "publication"])
def test_formalization_real_financial_writers_both_orders(world, winner, change):
    from modules.debts.domain.balance_update import BalanceUpdateCommand
    from modules.debts.domain.balance_version import BalanceReason, BalanceSource
    from modules.debts.domain.debt import DebtStatus
    from modules.debts.infrastructure.repositories.django_balance_repository import (
        DjangoBalanceRepository,
    )
    from modules.identity.infrastructure.django.models import Membership
    from modules.policy.application.version_commands import CreateVersionCommand
    from modules.policy.infrastructure.repositories.django_policy_repository import (
        DjangoPolicyRepository,
        version_entity,
    )
    from modules.tenancy.application.tenant_context import TenantContext

    repo, actor, cmd, debt, _, root, original = setup(world)
    Membership.objects.create(
        tenant_id=debt.tenant_id, user_id=original.created_by_id, role="MANAGER"
    )
    staff = TenantContext(debt.tenant_id, original.created_by_id)
    if change == "publication":
        current = version_entity(original)
        draft = DjangoPolicyRepository().create_version(
            staff,
            root.id,
            CreateVersionCommand(1, current.terms, current.criteria, current.priority),
        )

    def modify():
        if change == "balance":
            return DjangoBalanceRepository().apply_update(
                staff,
                debt.id,
                BalanceUpdateCommand(
                    1,
                    uuid4().hex,
                    DebtStatus.OPEN,
                    Decimal("100"),
                    BalanceSource.MANUAL,
                    BalanceReason.BALANCE_CORRECTION,
                ),
            )
        return DjangoPolicyRepository().publish_version(staff, root.id, draft.id)

    def accept():
        return attempt(lambda: repo.accept(actor, cmd))

    first, second = locked_race(
        debt.tenant,
        accept if winner == "accept" else modify,
        modify if winner == "accept" else accept,
        first_is_counter=False,
    )
    assert Agreement.objects.count() == (1 if winner == "accept" else 0)
    if winner == "change":
        assert isinstance(second, str)
    else:
        assert first["receipt"]["terms"]["balance_version"] == 1


@pytest.mark.parametrize("winner", ["accept", "counter"])
def test_acceptance_against_counter_both_orders(world, settings, winner):
    from decimal import Decimal

    from modules.negotiation.application.counteroffers import GenerateCounterCommand
    from modules.negotiation.domain.counteroffers import CounterBudget
    from modules.negotiation.infrastructure.offers import DjangoOfferRepository

    settings.NEGOTIATION_IDEMPOTENCY_HMAC_KEY = "synthetic-agreement-counter-key-0001"
    repo, actor, cmd, debt, *_ = setup(world)
    counter = GenerateCounterCommand(
        cmd.session_id,
        cmd.expected_session_version,
        cmd.offer_revision_id,
        uuid4(),
        CounterBudget(Decimal("60"), Decimal("0")),
    )

    def accept():
        return attempt(lambda: repo.accept(actor, cmd))

    def propose():
        return attempt(lambda: DjangoOfferRepository().counter(actor, counter))

    first, second = locked_race(
        debt.tenant,
        accept if winner == "accept" else propose,
        propose if winner == "accept" else accept,
        first_is_counter=winner == "counter",
    )
    assert isinstance(first, dict)
    assert isinstance(second, str)
    assert Agreement.objects.count() == (1 if winner == "accept" else 0)
