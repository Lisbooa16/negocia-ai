# ADR-008 ? Persistent Security and Administrative Audit Trail

Status: Accepted. Date: 2026-12-08. Task: NEG-20.

## Context

NEG-16/17/18 emitted structured operational events after commit. Logs do not provide a durable, tenant-scoped audit source, and an on_commit callback cannot roll back a business mutation when audit persistence fails. Keep the existing Tenant ? User ? Membership ? business resource lock order.

## Decision

A dedicated hexagonal audit module owns PostgreSQL persistence. The frozen, slotted AuditEvent entity contains UUID id, UTC occurred_at, optional scalar actor_id/actor_ref, actor_verified, optional tenant_id, catalog action/outcome, optional target_type/target_id, optional reason_code, UUID correlation_id and frozen AuditMetadata. No updated_at exists. Domain and application remain independent of Django. Writer and reader ports are separate; writing exposes append only, reading requires explicit TenantContext and returns an immutable AuditPage with a tuple of entities. The normal API has no global reader or administrative override.

Identifiers are historical scalar snapshots rather than foreign keys: deleting a user or tenant cannot cascade into the trail; retention is independent of current business records. UUID and positive integer validation preserves identifier shape, but there is deliberately no referential existence check against current records. Indirect personal identifiers still require restricted access and a future privacy/disposal process; snapshots do not make events anonymous.

Database checks enforce allowed action/outcome/reason combinations, actor verification, positive actor identifiers, paired target identifiers/types and global authentication events. Additional checks explicitly reject NULL combinations that SQL three-valued CHECK semantics could otherwise accept. New migrations freeze catalog strings and do not import live enums. Prior identity/tenancy migrations remain unchanged.

## Catalog

Actions: auth.login, auth.logout, access.denied, tenant.create, tenant.change_status, creditor.create, creditor.update, creditor.change_status, membership.bootstrap, membership.change_role, membership.change_status.

Outcomes: SUCCESS, DENIED, FAILURE. SUCCESS has no reason and access.denied cannot succeed. Login denial reasons: INVALID_CREDENTIALS, RATE_LIMITED, CSRF_REJECTED. Access denial reasons: NOT_AUTHENTICATED, CSRF_REJECTED, MEMBERSHIP_DENIED, ROLE_DENIED, RESOURCE_NOT_FOUND_OR_OUT_OF_SCOPE, INVALID_CONTEXT. Administrative denial reasons: DUPLICATE_RESOURCE, BUSINESS_RULE_VIOLATION, INVALID_CONTEXT. FAILURE uses PERSISTENCE_FAILURE, or AUTHENTICATION_UNAVAILABLE for login. These are technical stable codes, never exception messages.

Targets: TENANT, CREDITOR, MEMBERSHIP. Authentication events are global. HTTP actor_id is supplied only by server authentication. CLI actor_ref is an unverified technical identifier (1?100 characters, existing allowlist), never proof of authority; operators must not put personal data or secrets in it. Unknown actors remain null. The HTTP response omits actor_ref and metadata entirely.

## Transactions and failure ownership

Repositories append success after the actual change, inside the existing atomic block, without introducing locks. Audit insertion failure propagates as AuditUnavailableError and rolls back the mutation, including an enclosing authorized_operation. An external rollback removes both mutation and success. No-op status changes, updates and idempotent manager bootstrap omit change events.

The old identity/tenancy audit adapters delegate to one writer. Their smaller legacy operational logs remain compatible; PostgreSQL is the source of truth and full audit entities/metadata are not copied to operational logs. on_commit is used only for legacy operational success logs. The append-only policy applies to application flows: there are no update/delete ports, write endpoints or audit admin registration. The underlying ORM and privileged database access can still modify rows.

HTTP exception handling owns HTTP denials/business failures after business atomic blocks have unwound; operational commands own their rejected attempts. Repositories no longer also emit duplicate-resource rejections. Failed attempts have no target identifier. The creditor HTTP adapter retains the server-validated TenantContext on the request only after authorized_operation yields (after locked revalidation for writes). The error handler uses that context, matched against the authenticated actor, to attribute duplicate/business-rule, scope and persistence failures to the authorized tenant after rollback. It never reconstructs context from URL, headers or body. Operational command rejections remain global. Membership/role denial events remain conservatively global when the operation never yielded an authorized context. Not-found/out-of-scope resources receive the same response without a global resource lookup. Tenant headers/payloads are never authoritative. No ordinary successful reads or health checks are audited.

Denial and logout writes are best effort in a fresh atomic block after rollback. Database failure, including failure to open that block, leaves the original denial/logout behavior intact and emits only a controlled operational code plus correlation ID through negocia.audit. There is no Redis fallback or claimed persistence during PostgreSQL unavailability. Required write/query failure returns 503; HTTP mutation/login failure attempts a separate FAILURE/PERSISTENCE_FAILURE event after rollback. A GET query outage logs a query failure and does not invent a business mutation event. Callers must not wrap a rejected operation and its failure-recording boundary in an external transaction they later roll back; the current HTTP and command compositions do not do so.

## Session consistency

Login authenticates through the existing adapter and preserves its verified user/password-hash snapshot and active-user revalidation. It establishes and explicitly saves the database session and required login event in one atomic block. Only after that block commits does the response publish the session cookie, using existing security settings and Vary: Cookie. modified=False prevents a second SessionMiddleware save after the view. A failed audit rolls back the new session, deletes the previous key outside rollback, flushes in-memory authentication and returns 503 without an authenticated response/cookie. The login success point is the commit of this session/event pair. SessionMiddleware must remain the database backend, and future middleware must not mutate authenticated login sessions after this boundary without reviewing this contract. Password-change race protections from NEG-18 remain in place.

Logout revokes the session first. Its event is best effort; inability to append never blocks revocation. This is an intentional availability exception to required administrative/login auditing.

## Correlation and sanitization

CorrelationMiddleware creates a fresh server UUID for every request and places X-Correlation-ID on responses, including handled errors. The client's header is ignored. A dedicated ContextVar is restored in finally; it controls correlation only, never tenant selection or authorization. Relevant CLI commands create their own scope; existing operational actor scoping still only labels an unverified reference. Direct internal operations without a scope receive a new ID per event, so multi-event internal callers should explicitly open correlation_scope.

AuditMetadata is an immutable typed allowlist with one controlled source enum (HTTP, CLI, INTERNAL), default INTERNAL. Unknown fields, nested values, arbitrary strings and invalid types are rejected before persistence. Current compatibility adapters use the default INTERNAL marker; attribution is through verified actor/context, not this diagnostic label. No password, hash, token, cookie, CPF, email, username, raw IP, body, headers, SQL, exception text or financial payload is accepted. Adding a field requires domain validation, privacy review and API exposure review.

## Queries and operations

GET /api/v1/tenants/{tenant_id}/audit-events/ reuses audit:read authorization: active Manager Membership and active tenant only; superuser is not an override. Filters are action, outcome and timezone-aware ISO 8601 occurred_from/occurred_to (inclusive). Unknown fields and inverted intervals fail with 400. limit is 1?100 (default 20), offset is nonnegative (default 0). SQL orders by occurred_at DESC, id DESC before slicing. Authorized PATCH/PUT/DELETE return 405. Actor references and metadata are omitted. The view applies Django never_cache at dispatch, including handled error and unsupported-method responses: Cache-Control contains private, no-store, no-cache, must-revalidate and max-age=0, with an Expires header.

Indexes: (tenant_id, occurred_at DESC, id DESC) supports tenant history and deterministic pages; (action, occurred_at DESC) supports action investigations; correlation_id supports operation reconstruction. There is no redundant tenant-only index. Offset pages can shift under concurrent inserts; there is no cross-page snapshot guarantee.

Operational deployment should use separate schema/migration credentials and a runtime role restricted to SELECT/INSERT on the audit table; no runtime UPDATE/DELETE grants. This deployment policy is documented rather than automatically changing existing database roles. Access to backups and database consoles needs equivalent restrictions. No WORM, cryptographic immutability, hash chain, RLS or protection against database administrators is claimed.

## Retention and capacity

Retain the trail under restricted access until an approved operational retention policy defines a purpose-based period, investigation holds and lawful disposal requirements. Do not infer a mandatory legal duration or full LGPD compliance from this module. Consider contractual obligations, indirect identifiers, data-subject requests, backups and secure disposal. A future purge must require explicit authorization, bounded filters/dry-run, holds review and independent traceable approval/execution evidence. No automatic purge or log import is implemented.

Automated denial traffic can grow this table. Track counts by action, denial volume, persistence failure rate, write latency, table/index size and retention backlog. Future capacity controls can include upstream rate limiting, alerting, storage budgets and reviewed retention; mandatory events must not be silently sampled. This delivery adds no monitoring services.

## Alternatives and consequences

Operational logs alone lack the required transaction guarantee. on_commit persistence can lose audit after business commit. Async Redis/queue persistence introduces another failure boundary. A generic repository, Django signals, event sourcing and WORM add unnecessary scope. Scalar snapshots simplify independent history at the cost of database referential existence checks. Mandatory auditing deliberately makes writes/login unavailable when the audit store is unavailable.

NEG-19 can use the existing writer/RecordAuditEvent and role/status actions inside the same Tenant ? User ? Membership lock transaction. Invitation/accept/revoke actions require a separately reviewed catalog and migration; no invitation or Membership management functionality is added here. Static import tests support dependency direction but do not prove runtime security.
