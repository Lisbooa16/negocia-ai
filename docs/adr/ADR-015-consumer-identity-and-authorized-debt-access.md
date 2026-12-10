# ADR-015 — Consumer identity and authorized debt access

Status: accepted for the controlled infrastructure scope. Date: 2026-12-10. NEG-25.

## Trust boundary and public availability

Consumer identity is independent of administrative User/Membership/TenantContext.
ConsumerPrincipal is an immutable collection of UUIDs, with no password, staff flag
or Django User inheritance. Knowing a CPF, UUID, balance, name or contract is never
authentication. No public or administrative endpoint issues grants. No management
command provisions verification or bypasses KYC.

IdentityVerifier must authenticate the evidence source, signature, civil identity,
tenant/customer binding, temporal validity and revocation. SecureGrantDelivery must
use a channel already bound to that verified identity. RevocationAuthority must
authenticate and authorize the exact operational tenant/resource scope. Only
unavailable adapters ship in runtime; synthetic adapters exist exclusively in tests.
The persistence adapter's issue method is a trusted internal port, intended only
for composition behind IdentityVerifier, not an evidence verification boundary.

CONSUMER_ACCESS_ENABLED defaults to false. App startup rejects true because no real
identity and delivery integration has been approved or implemented. There is no
adapter path setting or environment-based KYC bypass. Tests alone use Django's
in-process override_settings after startup. A future provider integration must add
reviewed composition and startup checks before enabling this flag. KYC and public
consumer authentication are **not complete**.

## Credentials, grants and sessions

Grant credentials use `cg1_` plus 32 cryptographically random bytes encoded as
canonical base64url; independent session credentials use `cs1_`. Tokens are strict
ASCII, 47 characters, with no whitespace normalization. Only SHA-256 digests of
these high-entropy credentials are persisted. UUID, SECRET_KEY, CPF HMAC and staff
invitation credentials are never used to generate consumer credentials.

Provider evidence is represented by a unique provider/opaque technical reference.
The provider is responsible for references containing no personal data: syntax
alone cannot establish that. No raw evidence, CPF, documents, biometrics, selfies
or provider payloads are stored. Reusing evidence cannot create another grant or
reactivate revoked evidence; a new authorized assertion is needed for a new grant.

Issuance verifies externally before taking locks, then atomically persists
verification, grant and mandatory confirmation/issuance audit. Delivery occurs
after commit, outside business locks. If delivery fails, possession of the original
grant credential authorizes cancellation of that same grant. This security
revocation commits even when best-effort cancellation audit fails. An unavailable
database can prevent cancellation; production integration needs reconciliation and
an incident procedure for ambiguous delivery failures before pilot approval.

Grants have 600-second absolute validity, capped by verification expiry, and one
consumption. Sessions have 1800-second absolute validity, also capped by verification
expiry. Grant expiry after consumption does not invalidate a still-valid session.
Grant revocation, verification expiry/revocation and tenant suspension do. No sliding
expiration, refresh, JWT or automatic session recovery. A lost exchange response
requires a newly verified issuance; the raw session secret cannot be recovered.

## Locking, authorization and atomicity

All stateful operations use Tenant → Customer → Verification → Grant → Session.
The preliminary lookup by high-entropy digest only discovers scope; all relevant
relationships and state are revalidated after locks. Administrative mutations keep
their existing Tenant → User → Membership → resource ordering. No external provider
or Redis calls occur while the consumer store holds business locks.

Exchange consumes the grant, creates one session and appends mandatory success audit
in one PostgreSQL transaction. Any failure rolls back all three; no cookie is emitted.
Uniqueness guarantees one digest and one session per grant. Revocation and suspension
serialize with exchange through the same tenant row. Revocation never clears an
earlier consumed_at timestamp. Operational revocation defaults to unavailable and
requires a scoped RevocationAuthority, including direct persistence callers.

ResolveConsumerContext authenticates only the dedicated persisted session cookie.
It never reads administrative request.user, tenant/customer headers, query filters
or Authorization Bearer. ConsumerSessionAuthentication and ConsumerPermission are
local to consumer debt views. DRF's global staff authentication is unchanged.

ConsumerContext transiently retains a repr-hidden credential, enabling every SQL
reader call to reauthenticate under locks, compare the entire persisted principal,
and reject forged contexts, stale sessions and administrative TenantContext values.
A manually constructed principal or context is not proof of authentication. A
Python caller with an actual valid session credential can read only its scope.
Secrets and contexts must never be serialized or logged by future integrations.

Read adapters retain locks through scoped financial SQL and mandatory audit commit.
This defines authorization at the committed read transaction. A revocation that
commits first blocks that read. An already-authorized response can finish after a
later revocation; there is no retroactive cancellation. Logout similarly serializes,
commits session revocation first and attempts audit independently. It never logs out
staff and remains idempotent for unknown/missing credentials.

## HTTP, CSRF and volume limits

All five endpoints live under `/api/v1/consumer/` and return 503 while disabled:

| Method | Path | Contract |
| --- | --- | --- |
| GET | auth/csrf/ | Masked Django CSRF token and CSRF cookie |
| POST | auth/exchange/ | One-use token in bounded JSON body; authenticated + expiry |
| POST | auth/logout/ | Idempotent 204; consumer cookie deletion |
| GET | debts/ | Own visible debt page; default limit 20, maximum 100 |
| GET | debts/{debt_id}/ | Own visible debt or equivalent 404 |

Explicit Django-compatible CSRF checking protects both POSTs, before quotas and
business parsing, including anonymous exchange. This does not depend on a staff
session. The CSRF cookie may coexist with staff's normal Django CSRF mechanism;
clients must fetch a current token after staff login rotates it.

The separate cookie `negocia_consumer_session` is HttpOnly, Secure, SameSite=Lax,
host-only, path `/api/v1/consumer/`, with Max-Age no greater than the remaining
absolute session lifetime. Secure defaults to true even locally; integration tests
alone disable it for HTTP test clients. HTTPS development can retain the secure
default. Deletion uses the same name, path and host scope. Session credentials are
never returned in JSON. Staff and consumer cookies coexist.

JSON bodies are limited to 1024 bytes by Content-Length and bounded stream reads;
this check now precedes DRF authentication/permissions and the explicit CSRF check.
Read at most 1025 bytes from the raw Django stream, reject excess with 413, and
rewind accepted bytes before CSRF. CSRF receives the original Django HttpRequest,
so its POST lookup cannot invoke DRF's parser. Unsupported/form/multipart media
types and absent/inaccurate Content-Length are bounded too. An oversized request
returns 413 even without valid CSRF; accepted-size requests still validate CSRF
before consuming any business quota.
grant token length and format are independently checked. Deployment ingress must
also cap consumer POST request bodies at 1024 bytes to bound allocation before Django.
Only the token field is allowed in exchange; context filters are rejected on reads.

Redis reuses the atomic two-counter Lua algorithm with an independent consumer-access
namespace and domain-separated HMAC-SHA-256 keys. CONSUMER_RATE_HMAC_KEY must be a
separate secret of at least 32 characters; there is no SECRET_KEY fallback. It must
not equal the staff limiter or CPF key. Quotas: 5 per token and 10 per REMOTE_ADDR
per 300 seconds. X-Forwarded-For is not trusted. Reads use independent quotas of
120 per session and 300 per origin per 300 seconds. Redis is contacted outside
consumer-store locks, and never holds raw tokens in keys. Quota excess returns 429
with Retry-After; missing key, missing Redis URL or outage returns sanitized 503.

Responses are private/no-store, vary on Cookie and carry the existing server-generated
X-Correlation-ID. Successful exchange contains only authenticated and expires_at.
Invalid, missing, expired, consumed and revoked credentials share invalid_credentials.
Authentication failures use 403, following the existing DRF cookie-auth convention;
invalid exchange payloads or credential formats use 400 before grant lookup.
DRF is not used to serialize internal model errors or provider exceptions.

## Financial SQL and minimization

ConsumerDebtReader is separate from administrative DebtRepository. SQL filters on
tenant/customer through Contract and requires ACTIVE tenant, creditor and portfolio,
OPEN debt, and matching tenant/creditor parent chains. SETTLED/CANCELLED and inactive
chains disappear. Known foreign and hidden UUIDs share the nonexistent 404 result.
Counts cover visible rows only. Pagination uses SQL LIMIT/OFFSET and deterministic
created_at/id ordering, without loading all records or N+1 creditor queries.

Allowlist: id, creditor_name, outstanding_amount, currency, due_date, balance_version.
Creditor display_name falls back to legal_name. Contract references are omitted:
no approved safe presentation strategy exists for external_reference. Money uses
two-decimal strings; BRL is preserved. No CPF, customer/tenant/portfolio IDs,
internal history, actor IDs or administrative notes are returned.

Four correlated subqueries compare each returned projection with its latest
snapshot's version, amount, currency and status. Missing/divergent snapshots return
503 without repair or financial output. Only the requested SQL page is validated.
The current projection reflects NEG-26 updates. Privileged SQL can still alter both
projection and history consistently; no RLS or immutable-history triggers are added.
Visibility is not NEG-39 negotiation eligibility and grants no right to negotiate.

## Physical constraints and typed audit

New additive migrations install conventional protected ORM ForeignKeys and validated,
NOT DEFERRABLE composite PostgreSQL FKs with ON UPDATE/DELETE RESTRICT:

* Verification(tenant, customer) → Customer(tenant, id).
* Grant(tenant, customer, verification) → Verification(tenant, customer, id).
* Session(tenant, customer, verification, grant) → Grant(tenant, customer, verification, id).
* Audit(tenant, consumer_actor, consumer_session) → Session(tenant, customer, id).

Referenced compound unique keys, unique digests, one session per grant, catalog/
digest shape checks and state/timestamp checks complement application revalidation.
Privileged SQL still has mutation capabilities; these constraints enforce relational
integrity rather than application-level immutable identities. SQLite is useful only
for unit/development checks and does not prove compound integrity or concurrency.

Audit actor kinds: STAFF, CONSUMER, SYSTEM, DECLARED, ANONYMOUS. STAFF preserves the
legacy positive integer actor_id. CONSUMER has separate technical customer/session
UUIDs and a required tenant, never a fictitious User. Constraints reject mixed actors.
Historical verified staff become STAFF; legacy actor_ref becomes DECLARED; remaining
unverified events become ANONYMOUS, without inventing trusted historical actors.

Confirmation, issuance, consumption, operational revocation and financial reads have
mandatory audit. Successful reads cannot release data before audit commit. List
targets use the authenticated session; detail uses only a visible authorized debt.
Denied requests audit best effort with proven context only, never an external target.
Events use the attempted consumer operation, with consumer.access.request for
bootstrap/general requests. CSRF, invalid credentials, rate exhaustion and out-of-scope
reads are DENIED with their distinct reasons. Redis unavailability is FAILURE /
RATE_LIMITER_UNAVAILABLE; financial inconsistency and database/mandatory-audit errors
are FAILURE / PERSISTENCE_FAILURE. Missing external configuration uses FAILURE /
AUTHENTICATION_UNAVAILABLE. The new audit migration updates the database catalog
without changing historical events or administrative result combinations. When no
authorized resource ID is available, both target_type and target_id remain null,
including mandatory targetless events and best-effort operational failures.
The service explicitly maps consumer actions to target types, rather than inferring
from the consumer prefix. Metadata contains no tokens, digests, CPF, amounts, payload,
contract reference or evidence. Administrative audit RBAC remains intact and exposes
the additional actor type/UUID fields only through its existing authorized API.

## Before the pilot and NEG-54

Approve and integrate a real identity provider, verified delivery channel, revocation
authority, retries/reconciliation, secret management, ingress limits and HTTPS. Review
audit/verification/session retention, privacy controls and incident response. Evidence
references need a provider contract guaranteeing no personal content. Rate quotas and
tenant-level serialization need load review. No complete LGPD compliance is claimed.
NEG-54 may implement portal UX against these five contracts after these dependencies
are resolved. This ADR does not deliver a public portal, negotiation, payment or KYC.
