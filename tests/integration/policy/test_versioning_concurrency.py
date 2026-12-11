from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier, Event

import pytest
from django.db import connection, connections, transaction

from modules.audit.infrastructure.django.models import AuditEvent
from modules.debts.infrastructure.django.models import Portfolio
from modules.identity.domain.exceptions import AccessDeniedError
from modules.identity.infrastructure.django.models import Membership, User
from modules.policy.application.version_commands import CreateVersionCommand, VersionFilters
from modules.policy.domain.exceptions import PolicyRelationshipError, PolicyVersionConflictError
from modules.policy.domain.selection_criteria import SelectionCriteria
from modules.policy.infrastructure.django.models import NegotiationPolicy, NegotiationPolicyVersion
from modules.policy.infrastructure.repositories.django_policy_repository import (
    DjangoPolicyRepository,
)
from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.infrastructure.django.models import Creditor, Tenant
from tests.integration.debts.test_portfolio_concurrency import wait_for_lock
from tests.unit.policy.helpers import terms

from .helpers import create, creditor, portfolio

pytestmark = pytest.mark.django_db(transaction=True)


def command(expected=1):
    return CreateVersionCommand(expected, terms(), SelectionCriteria(), 100)


def test_two_revisions_same_expected_version(world):
    a, _, users = world
    root = create(a, users["ma"], creditor(a))
    context = TenantContext(a.id, users["ma"].pk)
    barrier = Barrier(2)

    def run():
        try:
            barrier.wait(10)
            DjangoPolicyRepository().create_version(context, root.policy.id, command())
            return 201
        except PolicyVersionConflictError as exc:
            assert exc.code == "version_conflict"
            return 409
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(run), pool.submit(run)]
        assert sorted(f.result(20) for f in futures) == [201, 409]
    assert list(
        NegotiationPolicyVersion.objects.order_by("version").values_list("version", flat=True)
    ) == [1, 2]
    events = AuditEvent.objects.filter(action="policy.version.create", outcome="SUCCESS")
    assert events.count() == 1 and events.get().target_type == "POLICY_VERSION"


def test_two_publications_one_mutation_one_replay(world):
    a, _, users = world
    root = create(a, users["ma"], creditor(a))
    context = TenantContext(a.id, users["ma"].pk)
    barrier = Barrier(2)

    def run():
        try:
            barrier.wait(10)
            return DjangoPolicyRepository().publish_version(
                context, root.policy.id, root.latest_version.id
            )
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(run), pool.submit(run)]
        results = [f.result(20) for f in futures]
    assert sorted(r.replayed for r in results) == [False, True]
    assert results[0].version == results[1].version
    event = AuditEvent.objects.get(action="policy.version.publish", outcome="SUCCESS")
    assert event.target_id == root.latest_version.id and event.target_type == "POLICY_VERSION"
    assert NegotiationPolicyVersion.objects.count() == 1


@pytest.mark.parametrize(
    "change", ["revision", "disable", "tenant", "revoke", "demote", "user", "creditor", "portfolio"]
)
@pytest.mark.parametrize("winner", ["change", "publication"])
def test_publication_observes_authoritative_commit_order(world, change, winner):
    a, _, users = world
    parent = creditor(a)
    grouping = portfolio(a, parent)
    root = create(a, users["ma"], parent, grouping)
    context = TenantContext(a.id, users["ma"].pk)
    repo = DjangoPolicyRepository()
    ready = Event()
    pids = []

    def mutate():
        with transaction.atomic():
            Tenant.objects.select_for_update().get(pk=a.id)
            if change in ("revoke", "demote", "user"):
                User.objects.select_for_update().get(pk=users["ma"].pk)
                list(
                    Membership.objects.select_for_update().filter(user=users["ma"], tenant_id=a.id)
                )
            if change in ("creditor", "portfolio"):
                Creditor.objects.select_for_update().get(pk=parent.id)
            if change == "portfolio":
                Portfolio.objects.select_for_update().get(pk=grouping.id)
            if change == "revision":
                repo.create_version(context, root.policy.id, command())
            elif change == "disable":
                repo.change_status(context, root.policy.id, False)
            elif change == "tenant":
                Tenant.objects.filter(pk=a.id).update(status="SUSPENDED")
            elif change == "revoke":
                Membership.objects.filter(tenant_id=a.id, user=users["ma"]).update(
                    status="INACTIVE"
                )
            elif change == "demote":
                Membership.objects.filter(tenant_id=a.id, user=users["ma"]).update(role="OPERATOR")
            elif change == "user":
                User.objects.filter(pk=users["ma"].pk).update(is_active=False)
            elif change == "creditor":
                Creditor.objects.filter(pk=parent.id).update(status="INACTIVE")
            else:
                Portfolio.objects.filter(pk=grouping.id).update(status="INACTIVE")

    def publish():
        return repo.publish_version(context, root.policy.id, root.latest_version.id)

    def worker():
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                pids.append(cursor.fetchone()[0])
            ready.set()
            return publish() if winner == "change" else mutate()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            Tenant.objects.select_for_update().get(pk=a.id)
            if winner == "publication":
                publish()
            future = pool.submit(worker)
            assert ready.wait(10)
            wait_for_lock(pids[0])
            if winner == "change":
                mutate()
        if winner == "change":
            expected = (
                PolicyVersionConflictError
                if change in ("revision", "disable")
                else PolicyRelationshipError
                if change in ("creditor", "portfolio")
                else AccessDeniedError
            )
            with pytest.raises(expected):
                future.result(15)
        else:
            future.result(15)
    selected = NegotiationPolicyVersion.objects.get(pk=root.latest_version.id)
    assert selected.status == ("PUBLISHED" if winner == "publication" else "DRAFT")
    events = AuditEvent.objects.filter(action="policy.version.publish", outcome="SUCCESS")
    assert events.count() == (1 if winner == "publication" else 0)
    if events.exists():
        assert events.get().target_id == selected.id
    assert NegotiationPolicyVersion.objects.count() == (2 if change == "revision" else 1)


def test_distinct_tenants_do_not_block(world):
    a, b, users = world
    first = create(a, users["ma"], creditor(a))
    second = create(b, users["mb"], creditor(b))

    def run():
        try:
            return DjangoPolicyRepository().publish_version(
                TenantContext(b.id, users["mb"].pk), second.policy.id, second.latest_version.id
            )
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            Tenant.objects.select_for_update().get(pk=a.id)
            DjangoPolicyRepository().publish_version(
                TenantContext(a.id, users["ma"].pk), first.policy.id, first.latest_version.id
            )
            assert not pool.submit(run).result(10).replayed
    assert (
        AuditEvent.objects.filter(action="policy.version.publish", outcome="SUCCESS").count() == 2
    )


@pytest.mark.parametrize("parent_kind", ["creditor", "portfolio"])
@pytest.mark.parametrize("winner", ["deactivate", "reactivate"])
def test_reactivation_and_parent_deactivation_are_serialized(world, parent_kind, winner):
    a, _, users = world
    parent = creditor(a)
    grouping = portfolio(a, parent)
    root = create(a, users["ma"], parent, grouping)
    context = TenantContext(a.id, users["ma"].pk)
    repo = DjangoPolicyRepository()
    repo.change_status(context, root.policy.id, False)
    ready = Event()
    pids = []

    def deactivate():
        with transaction.atomic():
            Tenant.objects.select_for_update().get(pk=a.id)
            Creditor.objects.select_for_update().get(pk=parent.id)
            if parent_kind == "portfolio":
                Portfolio.objects.select_for_update().get(pk=grouping.id)
                Portfolio.objects.filter(pk=grouping.id).update(status="INACTIVE")
            else:
                Creditor.objects.filter(pk=parent.id).update(status="INACTIVE")

    def reactivate():
        return repo.change_status(context, root.policy.id, True)

    def worker():
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                pids.append(cursor.fetchone()[0])
            ready.set()
            return reactivate() if winner == "deactivate" else deactivate()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            Tenant.objects.select_for_update().get(pk=a.id)
            if winner == "reactivate":
                reactivate()
            future = pool.submit(worker)
            assert ready.wait(10)
            wait_for_lock(pids[0])
            if winner == "deactivate":
                deactivate()
        if winner == "deactivate":
            with pytest.raises(PolicyRelationshipError):
                future.result(15)
        else:
            future.result(15)
    assert NegotiationPolicy.objects.get(pk=root.policy.id).enabled == (winner == "reactivate")
    assert AuditEvent.objects.filter(action="policy.status.change", outcome="SUCCESS").count() == (
        2 if winner == "reactivate" else 1
    )


@pytest.mark.parametrize("operation", ["list", "detail", "effective"])
@pytest.mark.parametrize("mutation", ["publish", "disable"])
def test_read_keeps_root_history_and_selection_consistent(world, monkeypatch, operation, mutation):
    from django.utils import timezone

    a, _, users = world
    root = create(a, users["ma"], creditor(a))
    context = TenantContext(a.id, users["ma"].pk)
    repo = DjangoPolicyRepository()
    if mutation == "disable":
        repo.publish_version(context, root.policy.id, root.latest_version.id)
    before = NegotiationPolicy.objects.get(pk=root.policy.id)
    ready, start = Event(), Event()
    pids = []
    original = DjangoPolicyRepository._validate_history

    def mutate():
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                pids.append(cursor.fetchone()[0])
            ready.set()
            assert start.wait(10)
            if mutation == "publish":
                return DjangoPolicyRepository().publish_version(
                    context, root.policy.id, root.latest_version.id
                )
            return DjangoPolicyRepository().change_status(context, root.policy.id, False)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(mutate)
        assert ready.wait(10)

        def validate(self, selected_context, policy):
            if self is not repo:
                return original(self, selected_context, policy)
            # The root has already been hydrated. Force the writer to attempt its
            # commit at exactly the boundary that previously produced false 503s.
            assert policy.updated_at == before.updated_at and policy.enabled
            start.set()
            wait_for_lock(pids[0])
            assert not future.done()
            original(self, selected_context, policy)

        with monkeypatch.context() as patch:
            patch.setattr(DjangoPolicyRepository, "_validate_history", validate)
            if operation == "list":
                result = repo.list_versions(
                    context, root.policy.id, VersionFilters(), 0, 20
                ).results[0]
            elif operation == "detail":
                result = repo.get_version(context, root.policy.id, root.latest_version.id)
            else:
                # A future evaluation includes the concurrent publication if a
                # torn read incorrectly observes it after reading the old root.
                result = repo.get_effective_version(
                    context, root.policy.id, timezone.now() + timedelta(days=1)
                )
        if operation == "effective" and mutation == "publish":
            assert result is None
        else:
            assert result.status == ("DRAFT" if mutation == "publish" else "PUBLISHED")
        future.result(15)
    current = repo.get_version(context, root.policy.id, root.latest_version.id)
    assert current.status == "PUBLISHED"
    effective = repo.get_effective_version(context, root.policy.id, timezone.now())
    assert (effective is None) == (mutation == "disable")
