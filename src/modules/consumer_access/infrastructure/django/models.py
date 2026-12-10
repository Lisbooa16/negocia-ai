from typing import ClassVar

from django.db import models
from django.db.models import F, Q


class ConsumerVerification(models.Model):
    id = models.UUIDField(primary_key=True, editable=False)
    tenant = models.ForeignKey("tenancy.Tenant", on_delete=models.PROTECT, editable=False)
    customer = models.ForeignKey("debts.Customer", on_delete=models.PROTECT, editable=False)
    verification_method = models.CharField(max_length=24, default="EXTERNAL_IDENTITY")
    provider = models.CharField(max_length=100)
    evidence_reference = models.CharField(max_length=100)
    status = models.CharField(max_length=8, default="VERIFIED")
    verified_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True)

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["tenant", "customer", "id"], name="cv_scope_unique"),
            models.UniqueConstraint(
                fields=["provider", "evidence_reference"], name="cv_evidence_unique"
            ),
            models.CheckConstraint(
                condition=Q(verification_method="EXTERNAL_IDENTITY"), name="cv_method"
            ),
            models.CheckConstraint(condition=Q(expires_at__gt=F("verified_at")), name="cv_expiry"),
            models.CheckConstraint(
                condition=Q(status="VERIFIED", revoked_at__isnull=True)
                | Q(status="REVOKED", revoked_at__isnull=False, revoked_at__gte=F("verified_at")),
                name="cv_state",
            ),
            models.CheckConstraint(
                condition=Q(provider__regex=r"^[A-Za-z0-9_-]{1,100}$")
                & ~Q(provider__regex=r"[^A-Za-z0-9_-]"),
                name="cv_provider",
            ),
            models.CheckConstraint(
                condition=Q(evidence_reference__regex=r"^[A-Za-z0-9_-]{1,100}$")
                & ~Q(evidence_reference__regex=r"[^A-Za-z0-9_-]"),
                name="cv_evidence",
            ),
        ]


class ConsumerGrant(models.Model):
    id = models.UUIDField(primary_key=True, editable=False)
    tenant = models.ForeignKey("tenancy.Tenant", on_delete=models.PROTECT, editable=False)
    customer = models.ForeignKey("debts.Customer", on_delete=models.PROTECT, editable=False)
    verification = models.ForeignKey(ConsumerVerification, on_delete=models.PROTECT, editable=False)
    token_digest = models.CharField(max_length=64, unique=True, editable=False)
    status = models.CharField(max_length=8, default="ISSUED")
    issued_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True)
    revoked_at = models.DateTimeField(null=True)

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["tenant", "customer", "verification", "id"], name="cg_scope_unique"
            ),
            models.CheckConstraint(
                condition=Q(token_digest__regex=r"^[0-9a-f]{64}$")
                & ~Q(token_digest__regex=r"[^0-9a-f]"),
                name="cg_digest",
            ),
            models.CheckConstraint(condition=Q(expires_at__gt=F("issued_at")), name="cg_expiry"),
            models.CheckConstraint(
                condition=Q(status="ISSUED", consumed_at__isnull=True, revoked_at__isnull=True)
                | Q(status="CONSUMED", consumed_at__isnull=False, revoked_at__isnull=True)
                | Q(status="REVOKED", revoked_at__isnull=False),
                name="cg_state",
            ),
            models.CheckConstraint(
                condition=Q(consumed_at__isnull=True)
                | Q(consumed_at__gte=F("issued_at"), consumed_at__lt=F("expires_at")),
                name="cg_consumed_time",
            ),
            models.CheckConstraint(
                condition=Q(revoked_at__isnull=True) | Q(revoked_at__gte=F("issued_at")),
                name="cg_revoked_time",
            ),
            models.CheckConstraint(
                condition=Q(revoked_at__isnull=True)
                | Q(consumed_at__isnull=True)
                | Q(revoked_at__gte=F("consumed_at")),
                name="cg_revoke_after_consume",
            ),
        ]


class ConsumerSession(models.Model):
    id = models.UUIDField(primary_key=True, editable=False)
    tenant = models.ForeignKey("tenancy.Tenant", on_delete=models.PROTECT, editable=False)
    customer = models.ForeignKey("debts.Customer", on_delete=models.PROTECT, editable=False)
    verification = models.ForeignKey(ConsumerVerification, on_delete=models.PROTECT, editable=False)
    grant = models.OneToOneField(ConsumerGrant, on_delete=models.PROTECT, editable=False)
    session_digest = models.CharField(max_length=64, unique=True, editable=False)
    created_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True)

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["tenant", "customer", "id"], name="cs_actor_scope_unique"
            ),
            models.CheckConstraint(
                condition=Q(session_digest__regex=r"^[0-9a-f]{64}$")
                & ~Q(session_digest__regex=r"[^0-9a-f]"),
                name="cs_digest",
            ),
            models.CheckConstraint(condition=Q(expires_at__gt=F("created_at")), name="cs_expiry"),
            models.CheckConstraint(
                condition=Q(revoked_at__isnull=True) | Q(revoked_at__gte=F("created_at")),
                name="cs_revoked_time",
            ),
        ]
