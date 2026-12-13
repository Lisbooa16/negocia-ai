from django.db.models import F, Q, Window
from django.db.models.functions import Lag

from modules.policy.domain.exceptions import PolicyStateUnavailableError
from modules.policy.infrastructure.django.models import NegotiationPolicyVersion


def validate_histories(context, policies):
    return validate_tenant_histories(context.tenant_id, policies)


def validate_tenant_histories(tenant_id, policies):
    """Batch NEG-28 metadata checks, with windows partitioned by root.

    Row-level financial/publication invariants and cross-tenant relationships are
    also protected by PostgreSQL constraints. No history is hydrated in Python.
    """
    rows = NegotiationPolicyVersion.objects.filter(
        tenant_id=tenant_id, policy_id__in=[policy.id for policy in policies]
    )
    chronology = rows.annotate(
        previous_created=Window(Lag("created_at"), partition_by=F("policy_id"), order_by="version")
    )
    if chronology.filter(
        Q(created_at__lt=F("policy__created_at")) | Q(created_at__lt=F("previous_created"))
    ).exists():
        raise PolicyStateUnavailableError("Policy history unavailable")
    publications = rows.filter(status="PUBLISHED").annotate(
        previous_start=Window(
            Lag("effective_from"), partition_by=F("policy_id"), order_by="version"
        ),
        previous_publication=Window(
            Lag("published_at"), partition_by=F("policy_id"), order_by="version"
        ),
    )
    if publications.filter(
        Q(effective_from__lte=F("previous_start"))
        | Q(published_at__lt=F("previous_publication"))
        | Q(published_at__gt=F("policy__updated_at"))
    ).exists():
        raise PolicyStateUnavailableError("Policy history unavailable")
