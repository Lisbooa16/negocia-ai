from uuid import UUID, uuid4

import pytest
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.db.migrations.exceptions import IrreversibleError
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from modules.agreements.domain.lifecycle import (
    AgreementStatus,
    TransitionEvidence,
    TransitionReason,
)
from modules.agreements.infrastructure.django.models import Agreement, AgreementEvent
from modules.agreements.infrastructure.lifecycle import DjangoAgreementLifecycle
from modules.audit.domain.enums import AuditActorKind
from modules.audit.infrastructure.correlation import correlation_id
from modules.audit.infrastructure.service import record
from tests.integration.agreements.test_formalization import setup

pytestmark = pytest.mark.django_db(transaction=True)


class SyntheticRuleAuthority:
    def __init__(self):
        self.rule = uuid4()
        self.actor = uuid4()

    def authorize(self, tenant_id, agreement_id):
        return self.actor

    def evidence(self, tenant_id, agreement_id, expected, target, now):
        source = Agreement.objects.get(id=agreement_id).status
        reason = {
            AgreementStatus.ACTIVE: TransitionReason.REGULARIZATION_CONFIRMED
            if source == "OVERDUE"
            else TransitionReason.PAYMENT_CONFIRMED,
            AgreementStatus.OVERDUE: TransitionReason.OBLIGATION_OVERDUE,
            AgreementStatus.CANCELLED: TransitionReason.CANCELLATION_APPROVED,
            AgreementStatus.BREACHED: TransitionReason.BREACH_APPROVED,
        }[target]
        return TransitionEvidence(
            tenant_id,
            agreement_id,
            expected,
            target,
            reason,
            uuid4(),
            now,
            True,
            self.rule if target in {AgreementStatus.CANCELLED, AgreementStatus.BREACHED} else None,
        )


@pytest.mark.parametrize(
    "path",
    [
        (AgreementStatus.CANCELLED,),
        (AgreementStatus.ACTIVE, AgreementStatus.CANCELLED),
        (AgreementStatus.OVERDUE, AgreementStatus.CANCELLED),
        (AgreementStatus.OVERDUE, AgreementStatus.BREACHED),
    ],
)
def test_rule_version_is_immutable_and_replayed_with_original_decision(world, path):
    repo, actor, cmd, debt, *_ = setup(world)
    aid = UUID(repo.accept(actor, cmd)["id"])
    authority = SyntheticRuleAuthority()
    lifecycle = DjangoAgreementLifecycle(authority)
    for version, target in enumerate(path, 1):
        key = uuid4()
        result = lifecycle.transition(debt.tenant_id, aid, target, version, key)
    before = AgreementEvent.objects.values().get(id=result["event_id"])
    assert before["rule_version"] == authority.rule
    assert before["actor_reference"] == authority.actor
    authority.rule = uuid4()
    assert lifecycle.transition(debt.tenant_id, aid, path[-1], len(path), key)["replayed"]
    assert AgreementEvent.objects.values().get(id=result["event_id"]) == before
    with pytest.raises(IntegrityError), transaction.atomic():
        AgreementEvent.objects.filter(id=result["event_id"]).update(rule_version=authority.rule)
    forged = {**before, "id": uuid4(), "sequence": before["sequence"] + 1, "rule_version": None}
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        AgreementEvent.objects.create(**forged)
    assert error.value.__cause__.diag.constraint_name == "agr_event_rule_version"
    assert repo.get(actor, aid, receipt=True)["terms_hash"] == cmd.terms_hash


def test_rule_history_cannot_be_lost_by_schema_reverse(world):
    repo, actor, cmd, debt, *_ = setup(world)
    aid = UUID(repo.accept(actor, cmd)["id"])
    DjangoAgreementLifecycle(SyntheticRuleAuthority()).transition(
        debt.tenant_id, aid, AgreementStatus.CANCELLED, 1, uuid4()
    )
    before = list(AgreementEvent.objects.order_by("sequence").values())
    with pytest.raises(IrreversibleError, match="Cannot discard"):
        MigrationExecutor(connection).migrate(
            [("agreements", "0004_agreementevent_agr_event_transition")]
        )
    assert list(AgreementEvent.objects.order_by("sequence").values()) == before
    assert ("agreements", "0005_agreementevent_rule_version_and_more") in MigrationExecutor(
        connection
    ).loader.applied_migrations


def test_upgrade_and_safe_reverse_preserve_existing_immutable_events(world):
    repo, actor, cmd, *_ = setup(world)
    repo.accept(actor, cmd)
    before = list(AgreementEvent.objects.values())
    leaves = MigrationExecutor(connection).loader.graph.leaf_nodes()
    baseline = [("agreements", "0004_agreementevent_agr_event_transition")]
    try:
        for _ in range(2):
            MigrationExecutor(connection).migrate(baseline)
            apps = MigrationExecutor(connection).loader.project_state(baseline).apps
            old = apps.get_model("agreements", "AgreementEvent")
            assert list(old.objects.values()) == [
                {k: v for k, v in row.items() if k != "rule_version"} for row in before
            ]
            MigrationExecutor(connection).migrate(leaves)
            assert list(AgreementEvent.objects.values()) == before
    finally:
        MigrationExecutor(connection).migrate(leaves)


def test_legacy_decision_without_rule_blocks_upgrade_without_rewriting_history(world):
    repo, actor, cmd, debt, *_ = setup(world)
    aid = UUID(repo.accept(actor, cmd)["id"])
    leaves = MigrationExecutor(connection).loader.graph.leaf_nodes()
    baseline = [("agreements", "0004_agreementevent_agr_event_transition")]
    MigrationExecutor(connection).migrate(baseline)
    apps = MigrationExecutor(connection).loader.project_state(baseline).apps
    old_event = apps.get_model("agreements", "AgreementEvent")
    old_agreement = apps.get_model("agreements", "Agreement")
    old_command = apps.get_model("agreements", "TransitionCommand")
    try:
        now = timezone.now()
        with transaction.atomic():
            event = old_event.objects.create(
                tenant_id=debt.tenant_id,
                agreement_id=aid,
                sequence=2,
                state_before="PENDING_PAYMENT",
                state_after="CANCELLED",
                reason="CANCELLATION_APPROVED",
                actor_reference=uuid4(),
                evidence_reference=uuid4(),
                correlation_id=correlation_id(),
                occurred_at=now,
            )
            old_agreement.objects.filter(id=aid).update(
                status="CANCELLED", version=2, updated_at=now
            )
            old_command.objects.create(
                tenant_id=debt.tenant_id,
                agreement_id=aid,
                key=uuid4(),
                expected_version=1,
                target="CANCELLED",
                event_id=event.id,
                created_at=now,
            )
            record(
                "agreement.transition",
                actor_kind=AuditActorKind.SYSTEM,
                tenant_id=debt.tenant_id,
                resource_id=aid,
                mandatory=True,
            )
        before = list(old_event.objects.order_by("sequence").values())
        with pytest.raises(IntegrityError) as error:
            MigrationExecutor(connection).migrate(leaves)
        assert error.value.__cause__.diag.constraint_name == "agr_event_rule_version"
        assert list(old_event.objects.order_by("sequence").values()) == before
        assert ("agreements", "0005_agreementevent_rule_version_and_more") not in MigrationExecutor(
            connection
        ).loader.applied_migrations
    finally:
        # Only the disposable test fixture is cleared; production has no repair/backfill path.
        assert connection.settings_dict["NAME"].startswith("test_")
        call_command("flush", interactive=False, verbosity=0)
        MigrationExecutor(connection).migrate(leaves)
