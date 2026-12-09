# ADR-009 — Tenant Membership Management and Invitation-Based Onboarding

Status: Accepted. Date: 2026-12-08. Task: NEG-19.

## Identity and authorization

User remains a global identity. Membership owns MANAGER/OPERATOR and ACTIVE/INACTIVE
within one tenant. Only Managers with an active identity, active Membership and active
tenant may list/read (`membership:list`) or mutate/invite (`membership:manage`).
There is no staff/superuser bypass, global User CRUD, deletion, third-party password
reset or email editing. PATCH accepts role/status only. Reads filter by authorized
tenant before fetching resources; foreign UUIDs and missing UUIDs both return 404.
Pagination uses SQL count/slice, deterministic created_at/id ordering, optional role
and status, offset >= 0 and limit 1–100. Unknown fields/filters are rejected.

## Email identity

Nonempty addresses use a deliberately restricted ASCII policy, outer whitespace
removal and lowercase for the whole address. Provider-specific aliases and dots are
preserved. International addresses require a future explicit policy change. Django
User.save and invitation use cases normalize; a database check rejects noncanonical
ASCII values written through bulk updates, and a partial unique index excludes the
empty string. Empty historical addresses remain valid for username/password login.
ASCII avoids divergent Python Unicode case folding and PostgreSQL collation behavior.
Uniqueness compares the stored canonical value, rather than a second case-folding
algorithm in the database.

The additive migration first validates all legacy addresses and checks normalized
duplicates, then updates them and creates constraints. It aborts with a sanitized
operational error on invalid/duplicate values; it never chooses an owner or merges
accounts. Run in a maintenance window with identity writes paused. Back up first.
An authorized operator must verify ownership out of band before correcting historical
addresses, including empty ones. Preserve IDs, passwords, sessions and Memberships.
Managers have no API for this procedure. Reverse migration removes added schema but
does not restore whitespace/case discarded during normalization.

## Invitations and onboarding

The frozen domain Invitation has UUID identity/tenant, canonical email, role,
SHA-256 digest, PENDING/ACCEPTED/REVOKED status, inviter and recipient references,
UTC creation/expiration/acceptance/revocation timestamps. ORM actor foreign keys use
PROTECT. Database checks enforce catalogs, digest shape, timestamp consistency and
expiry after creation. The pending tenant/email partial unique constraint includes
expired pending invitations; reissue revokes them before inserting a replacement.
No time-dependent index predicate uses NOW().

Tokens use secrets.token_urlsafe(32), providing 256 random bits. SHA-256 is appropriate
for these high-entropy tokens; there is no password-derived token. Only the digest is
persisted. The secret is absent from HTTP creation responses, audit, Redis keys and
operational logs. Accept takes the token in the request body, never in a query string.
Creation returns identical 202 receipt for existing and unknown global addresses.
Possession proves receipt of the invitation secret, not civil identity verification.

Anonymous acceptance requires token, username and password. Email comes from the
invitation; Django validates username and password against the candidate identity,
and set_password hashes the password. An existing email cannot create a second User.
An existing User requires a valid authenticated session, active persisted identity,
matching persisted email and a token-only body. No password/email/username is changed.
Existing Memberships cause a generic rejection; no silent promotion/reactivation.
Both flows create the Membership, consume the invitation and append two audit events
in one transaction. Anonymous creation never invents a verified actor. The created
identity is referenced by the Membership/accepted_by relationship. No automatic login
occurs; the client uses the existing login endpoint afterwards.

Invalid, expired, used, revoked, unavailable-tenant and incompatible-identity attempts
return the same invitation_unavailable response. Form errors are generic. Timing,
SMTP receipt and global username uniqueness can still have side channels; no claim of
constant-time account enumeration resistance is made.

## Serialization and last Manager

Every normal Membership write, bootstrap, invitation creation/reissue and acceptance
serializes on the Tenant row. Lock order is Tenant → Users ordered by primary key →
Memberships ordered by UUID → Invitation/business resource. The manager operation
preauthorizes before locking, resolves any target only in that tenant under its lock,
locks actor and target Users in one ordered query, then revalidates authorization.
This avoids actor-first/target-first inversions across tenants sharing Users. Accept
uses a preliminary digest lookup only to select a tenant, then locks the Tenant,
existing User/Membership and finally re-fetches the Invitation under lock. New User
uniqueness is enforced by PostgreSQL; identity races roll back atomically.

The final role/status is validated together. A departing eligible Manager (MANAGER,
ACTIVE, User.is_active) requires another eligible Manager counted under the Tenant
lock. No-op PATCH preserves updated_at and emits no change event. Role/status changes
have separate events with typed previous/new values and the same correlation ID.
Concurrent crossed demotions/deactivations allow at most one successful removal.

Privileged direct ORM/SQL writes bypass this application guarantee. Global identity
deactivation is outside this feature: a future normal operation must lock all affected
Tenants in deterministic order and preserve an eligible Manager in each. No operation
silently catches a deadlock as success.

## Delivery and compensation

Creation and audit commit before transaction.on_commit starts Django email delivery.
SMTP never runs inside the business transaction. A configured server URL is used only
as instructions for sending the token in a body; no Host header or token URL is used.
Tests use locmem; console is local-only and prints the secret, so its output must never
enter shared observability. Production accepts only the standard SMTP backend with
a finite positive timeout and HTTPS acceptance URL.

Transport failure emits only a technical invitation ID, then acquires the Tenant and
Invitation locks in a new transaction. If still pending, delivery_failed and revoke
events commit with revocation. Accepted invitations are preserved. If compensation
also fails, a separate sanitized alert is emitted and the token may remain valid until
expiry/reissue. SMTP timeout is ambiguous; an email may have reached the server.
There is no guaranteed delivery, retry worker, Celery or outbox. Process death between
commit and callback may leave an undelivered pending token. Reissue is the recovery
path and invalidates prior pending secrets. Operators must investigate compensation
alerts; no alert claims revocation succeeded. Explicit invitation listing/revocation
endpoints are deferred.

## CSRF, quotas and audit

SessionAuthentication remains enabled. Django csrf_protect also covers anonymous
acceptance, as with login. All mutations require CSRF. Redis uses separate invitation
namespaces and HMAC-pseudonymized actor/tenant/token/source keys, without raw IP, email
or token. Only REMOTE_ADDR is trusted. One atomic Lua operation updates independent
fixed-window counters with TTL: issue defaults 20/Manager and 100/tenant per hour;
accept defaults 10/source and 10/token per 300 seconds. Limits/windows are configurable.
Excess returns 429 with Retry-After; unavailable Redis returns 503 without mutation.
Shared origin/tenant limits can temporarily deny legitimate attempts. Redis is not the
source of truth for invitation state and login counters remain separate.

New audit actions: invitation.create/accept/revoke/delivery_failed and membership.create.
INVITATION is a new target type. Catalog and constraints evolve through new migrations.
Role/status transitions use typed metadata; no arbitrary metadata is accepted. Audit
failure rolls back identity, invitation and Membership writes. HTTP adapters explicitly
declare audit actions; the exception handler no longer guesses a creditor action from
POST/PATCH. Trusted authorized context survives rollback for failure attribution;
unproven invitation denials remain global. Secrets and personal email/username are not
recorded. Correlation IDs follow the existing middleware.

## Evidence and limits

Review correction: delivery_failed uses FAILURE/DELIVERY_UNAVAILABLE and remains a
mandatory event inside the compensation transaction. Failure to append it or the revoke
event rolls back the entire compensation. The after-commit callback explicitly restores
the original server correlation ID, even when executed outside the HTTP scope.
Quota rejections use DENIED/RATE_LIMITED; unavailable Redis uses
FAILURE/RATE_LIMITER_UNAVAILABLE. Issuance preserves its preauthorized attempt scope
separately from locked mutation authorization; acceptance remains global until its
credential has been validated. Audit persistence failure never permits a blocked attempt.
Historical events are preserved; migration 0004 only expands the catalog/constraint.
Expected email/username/Membership unique violations yield a generic invalid invitation;
other IntegrityErrors propagate from the adapter and become a sanitized persistence 503
at HTTP, with a technical failure event rather than an invalid-invitation denial.

Tests use real dedicated PostgreSQL 17 and Redis 7.4, independent connections and
barriers/observed row-lock waits. They cover crossed Managers, stale authorization,
replay, competing reissue/revoke/suspension/deactivation, global identity races,
shared Users across tenants, audit rollback, CSRF, quotas and additive migrations.
See docs/NEG-19-entrega.md for actual command outcomes and coverage. SQLite is a local
convenience only and is never evidence for PostgreSQL row locking. Real SMTP delivery
is not exercised by the automated locmem/failure tests.
