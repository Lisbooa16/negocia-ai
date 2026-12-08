from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime
from threading import Barrier
from uuid import uuid4

import pytest
from django.db import IntegrityError, connection, connections, transaction

from modules.audit.application.query import AuditFilters, AuditPagination
from modules.audit.domain.entities import AuditEvent
from modules.audit.domain.enums import AuditAction, AuditOutcome
from modules.audit.domain.exceptions import AuditUnavailableError
from modules.audit.infrastructure.correlation import correlation_scope
from modules.audit.infrastructure.django.models import AuditEvent as Row
from modules.audit.infrastructure.repositories.events import DjangoAuditReader, DjangoAuditWriter
from modules.identity.infrastructure.django.models import Membership
from modules.identity.infrastructure.repositories.memberships import DjangoMembershipRepository
from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.domain.entities import Creditor, Tenant
from modules.tenancy.domain.enums import CreditorStatus, TenantStatus
from modules.tenancy.infrastructure.django.models import Creditor as CreditorRow
from modules.tenancy.infrastructure.django.models import Tenant as TenantRow
from modules.tenancy.infrastructure.repositories.django_creditor_repository import (
    DjangoCreditorRepository,
)
from modules.tenancy.infrastructure.repositories.django_tenant_repository import (
    DjangoTenantRepository,
)

pytestmark = pytest.mark.django_db


def fail(self, event):
    raise AuditUnavailableError("synthetic failure")


@pytest.mark.parametrize(
    "operation",
    [
        "tenant_create",
        "tenant_status",
        "creditor_create",
        "creditor_update",
        "creditor_status",
        "bootstrap",
    ],
)
def test_required_failure_rolls_back(world, monkeypatch, operation):
    a, _, users, creditors = world
    Membership.objects.filter(tenant_id=a.id).delete()
    before = Row.objects.count()
    monkeypatch.setattr(DjangoAuditWriter, "append", fail)
    with pytest.raises(AuditUnavailableError):
        if operation == "tenant_create":
            DjangoTenantRepository().create(Tenant.create("New", "new"))
        elif operation == "tenant_status":
            DjangoTenantRepository().update_status(a.id, TenantStatus.SUSPENDED)
        elif operation == "creditor_create":
            DjangoCreditorRepository().create(
                TenantContext(a.id), Creditor.create(a.id, "new", "New")
            )
        elif operation == "creditor_update":
            DjangoCreditorRepository().update(
                TenantContext(a.id), creditors["a"][0].id, legal_name="Changed"
            )
        elif operation == "creditor_status":
            DjangoCreditorRepository().update_status(
                TenantContext(a.id), creditors["a"][0].id, CreditorStatus.INACTIVE
            )
        else:
            DjangoMembershipRepository().bootstrap_manager(a.slug, users["ma"].username, "operator")
    assert Row.objects.count() == before
    assert not TenantRow.objects.filter(slug="new").exists()
    assert TenantRow.objects.get(pk=a.id).status == "ACTIVE"
    assert not CreditorRow.objects.filter(tenant_id=a.id, external_reference="new").exists()
    original = CreditorRow.objects.get(pk=creditors["a"][0].id)
    assert original.legal_name == creditors["a"][0].legal_name and original.status == "ACTIVE"
    assert not Membership.objects.filter(tenant_id=a.id).exists()


def test_outer_rollback_and_idempotency(world):
    a = world[0]
    before = Row.objects.count()
    with pytest.raises(RuntimeError), transaction.atomic():
        DjangoTenantRepository().update_status(a.id, TenantStatus.SUSPENDED)
        assert Row.objects.count() == before + 1
        raise RuntimeError
    assert Row.objects.count() == before
    DjangoTenantRepository().update_status(a.id, TenantStatus.ACTIVE)
    DjangoCreditorRepository().update_status(
        TenantContext(a.id), world[3]["a"][0].id, CreditorStatus.ACTIVE
    )
    assert Row.objects.count() == before


@pytest.mark.parametrize(
    "changes",
    [
        {"action": "arbitrary"},
        {"outcome": "invalid"},
        {"reason_code": "secret"},
        {"actor_verified": True},
        {"actor_id": 0, "actor_verified": True},
        {"target_id": uuid4()},
        {"target_type": "invalid", "target_id": uuid4()},
        {"target_type": "TENANT"},
        {"reason_code": "RATE_LIMITED"},
        {"outcome": "DENIED"},
        {"tenant_id": uuid4()},
    ],
)
def test_database_constraints(changes):
    values = dict(
        id=uuid4(),
        occurred_at=datetime.now(UTC),
        action="auth.login",
        outcome="SUCCESS",
        correlation_id=uuid4(),
        actor_verified=False,
        metadata={},
    )
    values.update(changes)
    with pytest.raises(IntegrityError), transaction.atomic():
        Row.objects.create(**values)


def test_typed_reader_stable_order(world):
    a, b = world[:2]
    timestamp = datetime.now(UTC)
    writer = DjangoAuditWriter()
    values = [
        AuditEvent(
            uuid4(),
            timestamp,
            AuditAction.TENANT_CREATE,
            AuditOutcome.SUCCESS,
            uuid4(),
            tenant_id=a.id,
        )
        for _ in range(3)
    ]
    for value in values:
        writer.append(value)
    writer.append(replace(values[0], id=uuid4(), tenant_id=b.id))
    writer.append(replace(values[0], id=uuid4(), tenant_id=None))
    page = DjangoAuditReader().list_page(
        TenantContext(a.id), AuditFilters(occurred_from=timestamp), AuditPagination(2)
    )
    assert page.count == 3
    assert [event.id for event in page.results] == sorted(
        [event.id for event in values], reverse=True
    )[:2]
    assert all(event.tenant_id == a.id for event in page.results)


@pytest.mark.django_db(transaction=True)
def test_concurrent_tenants_and_rollback():
    if connection.vendor != "postgresql":
        pytest.skip("PostgreSQL required")
    tenants = [DjangoTenantRepository().create(Tenant.create(name, name)) for name in ("a", "b")]
    barrier = Barrier(2)

    def worker(index):
        try:
            with correlation_scope() as correlation:
                try:
                    with transaction.atomic():
                        barrier.wait(timeout=10)
                        DjangoCreditorRepository().create(
                            TenantContext(tenants[index].id),
                            Creditor.create(tenants[index].id, "new", "New"),
                        )
                        if index == 1:
                            raise RuntimeError
                except RuntimeError:
                    pass
                return correlation
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(worker, i) for i in range(2)]
        correlations = [future.result(timeout=15) for future in futures]
    assert correlations[0] != correlations[1]
    event = Row.objects.get(action="creditor.create")
    assert event.tenant_id == tenants[0].id and event.correlation_id == correlations[0]
    assert not CreditorRow.objects.filter(tenant_id=tenants[1].id).exists()


def test_writer_translates_database_failure():
    event = AuditEvent(
        uuid4(), datetime.now(UTC), AuditAction.TENANT_CREATE, AuditOutcome.SUCCESS, uuid4()
    )
    writer = DjangoAuditWriter()
    writer.append(event)
    with pytest.raises(AuditUnavailableError), transaction.atomic():
        writer.append(event)
    assert Row.objects.filter(pk=event.id).count() == 1
