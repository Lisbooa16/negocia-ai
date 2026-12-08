from io import StringIO
from uuid import uuid4

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from modules.audit.infrastructure.django.models import AuditEvent

pytestmark = pytest.mark.django_db


def test_command_correlation_and_rejection():
    slug = uuid4().hex
    options = {"name": "Synthetic", "slug": slug, "actor_ref": "operator-001", "stdout": StringIO()}
    call_command("create_tenant", **options)
    success = AuditEvent.objects.get(action="tenant.create", outcome="SUCCESS")
    with pytest.raises(CommandError):
        call_command("create_tenant", **options)
    failure = AuditEvent.objects.get(action="tenant.create", outcome="DENIED")
    assert success.correlation_id != failure.correlation_id
    assert failure.actor_ref == "operator-001" and not failure.actor_verified
    assert failure.tenant_id is None and failure.target_id is None
    assert AuditEvent.objects.count() == 2
