# ADR-010 — Customer Identity and Tenant-Scoped CPF Protection

Status: Accepted. Date: 2026-12-09. Task: NEG-21.

## Business identity and boundaries

Customer belongs to debts and is independent of the global administrative User and
tenant Membership. Creating a Customer never creates either identity. The immutable
Python entity contains UUID identity/tenant, normalized full_name, CPF fingerprint,
key version and UTC timestamps. Only the name can change; an identical normalized
name preserves updated_at and produces no mutation event. No creditor relationship,
status, contacts, civil identity verification, deletion or consumer login is added.

The CPF value object accepts exactly eleven ASCII digits or `000.000.001-91` style
punctuation, preserves leading zeroes, rejects repeated digits and validates both
check digits. Arbitrary whitespace/characters and numeric inputs are rejected.
Mathematical validity proves neither civil identity nor existence. The transient
value object hides digits from str/repr; persisted entities hide name/fingerprint.
Names preserve accents and legitimate Unicode, trim outer spaces, reject control,
surrogate and formatting characters, and have a 255-character limit.

Application use cases depend on explicit ports and TenantContext. Infrastructure
owns ORM, cryptography, consistency checks and mandatory audit transactions. Ports
return domain entities and a frozen page DTO, never Django models or QuerySets.

## Canonical keyed pseudonym

The fingerprint is the lowercase hex HMAC-SHA-256 of these concatenated bytes:

```text
b"negocia-ai:customer-cpf:v1\x00"
+ active_version.encode("ascii")
+ b"\x00"
+ tenant_uuid.bytes
+ normalized_eleven_ascii_digits
```

The fixed strategy domain, NUL-terminated restricted ASCII version, 16-byte UUID and
fixed-length CPF make this unambiguous. Same CPF/tenant/key/version converges;
different tenants have different pseudonyms. This is keyed pseudonymization, not
anonymization. Plain SHA-256 is unsuitable for the small CPF search space.

`CUSTOMER_CPF_HMAC_KEY` must be an independently generated random key of at least
32 bytes, encoded in strict standard Base64. `CUSTOMER_CPF_HMAC_KEY_VERSION` is
explicit (1–32 ASCII alphanumeric/underscore/hyphen characters). No fallback to
SECRET_KEY, login key, test key or unkeyed hash exists. Production rejects invalid
configuration at settings initialization. Local starts without a key to permit
setup; customer creation fails closed with 503 until configured and initialized.
Tests inject a dedicated synthetic key. Never reuse another secret or version a
changed key without a controlled identity migration.

Production additionally rejects the public test key (bytes 0 through 31), keys
consisting of a single repeated byte, and reuse of configured Django/login secrets
or SMTP/PostgreSQL/Redis passwords. Comparisons cover literal UTF-8 and decoded
Base64 representations and errors never include key material. These are safeguards
against obvious configuration mistakes, not proof of entropy. Secure random
generation and restricted secret-manager storage remain operational requirements.
Production configuration tests generate fresh random keys; the published fixture
remains limited to test settings and the local-settings Docker smoke test.

## Persisted trust anchor and bootstrap

After migrations an authorized deploy operator runs `initialize_customer_cpf_key`.
Run it with the deployed worker configuration before releasing customer-create
traffic; a nonzero exit status must block that release. On existing installations
it verifies the anchor without replacing it or rotating identities.
It creates singleton row id=1, storing version and a verifier, never the key:

```text
HMAC-SHA-256(key, b"negocia-ai:customer-cpf-key-verifier:v1\x00" + version_ascii)
```

This separate domain prevents confusing a verifier with a customer fingerprint.
The command takes a transaction-scoped PostgreSQL advisory lock (210021), then a
row lock if present. Workers cannot auto-initialize an absent row. An absent row
with any customers prevents initialization, including with the old key. Matching
initialization is idempotent; different version/key fails without changing state.
Before fingerprinting, creation and internal fingerprint lookup, the configured
version/verifier must match the persisted anchor (constant-time digest comparison).
Ordinary name reads/updates do not depend on the CPF key and remain available.

The unique constraint is `(tenant_id, cpf_fingerprint)` and deliberately excludes
key version. PostgreSQL is the final concurrent uniqueness authority. Only driver
diagnostics for this constraint translate to DuplicateCustomerError/HTTP 409.
Unrelated integrity errors remain persistence failures. A tenant/created_at/id
index supports deterministic SQL pagination; FK deletion uses PROTECT.

The anchor assumes trusted deployment/database administration. A privileged actor
who can replace both the key and anchor bypasses this operational safeguard; it
is not protection against database administrators. Restrict those rights, back up
the anchor with customers, and never delete/recreate it to resolve a mismatch.

## Rotation, identity correction and recovery

Original CPF is irrecoverable. Rotation is deliberately unsupported. On mismatch,
stop writes and restore the original verified key/version from the secret manager.
If the key is lost/compromised, plan a separate reviewed migration: pause identity
writes, back up the complete database, obtain the original CPFs again from an
authorized source or verified reimport, reconcile each source record to its existing
Customer UUID in its tenant, compute staged new fingerprints, validate all mappings
and uniqueness/counts, and switch all identities and the anchor atomically under a
maintenance plan with rollback. Never merge customers or assign a new UUID based
on an unverified match. A future correction procedure likewise requires explicit
authorization and audit. No such process is implemented by this card.

## Authorization, concurrency and audit

Managers have customer:list/read/create/update; Operators have list/read. Active
User, Membership and Tenant are required; staff/superuser never bypass membership.
Tenant selectors come from the authorized URL/context; payload selectors are
rejected. Missing/invalid context and mismatched entities fail before resource SQL.
All resource reads include tenant before UUID/fingerprint. Foreign/missing UUIDs
produce equivalent 404 and a scoped denial without an external resource ID.

Mutations reuse authorized_operation: preliminary authorization, transaction and
locks Tenant → User → Membership → Customer, then authoritative authorization
revalidation. Tenant mutations serialize same-tenant writes; independent tenants
remain separate. Row locks preserve update identity and no-op semantics. The
bootstrap advisory lock never acquires tenant locks, avoiding inverse lock order.

Customer mutations and mandatory customer.create/update SUCCESS events commit in
one transaction. Audit failure rolls back changes; enclosing rollback also removes
the event. Only operational log emission is deferred until commit. Rejections and
failures reuse the existing post-rollback mechanism and explicit audit_action,
retaining only previously proven tenant scope. Catalog constraints are evolved in
a new audit migration; historical migrations remain untouched.

Audit stores identifiers, action, outcome and correlation ID, without name, CPF,
fingerprint, key or payload metadata. API exposes only UUID/name/timestamps. CPF is
write-only and never a URL filter. Strict serializers reject unknown/immutable
fields and numeric CPF coercion. Sessions and CSRF remain mandatory for writes;
Customer responses including DRF errors use no-store/private and server-generated
X-Correlation-ID. OpenAPI documents the same contract and remains restricted in
production by existing configuration.

## Residual risks and future work

The name remains plaintext personal data protected by RBAC/tenant scoping; databases,
backups and transport require infrastructure encryption and restricted access.
Fingerprint is also personal data. Before the pilot, define retention/legal basis,
authorized correction/erasure and incident procedures, review RLS and sanitize
proxies/APM/error monitoring: never capture request bodies, CPF query strings, SQL
parameters, frame locals, keys or consumer names. sensitive_post_parameters does
not by itself sanitize JSON or third-party telemetry. No claim of full LGPD
compliance or encryption of all personal data is made. No retention/deletion job
is introduced without an approved business policy.

NEG-22 portfolios can be introduced independently. NEG-23 Contract should reference
Customer and enforce same-tenant relationships; no direct creditor_id belongs on
Customer. NEG-24 CSV import can reuse CPF normalization, the fingerprinter port and
tenant-scoped get_by_fingerprint, with controlled source authorization and audit;
it must not add a global lookup or silently rotate the key.
