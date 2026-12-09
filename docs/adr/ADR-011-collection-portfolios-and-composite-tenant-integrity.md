# ADR-011 - Collection Portfolios and Composite Tenant Integrity

Status: Accepted. Date: 2026-12-09. Task: NEG-22.

## Portfolio and application boundaries

Portfolio is a collection grouping in the existing debts module. Its frozen, slotted
Python entity contains UUID id/tenant_id/creditor_id, external_reference, name,
ACTIVE/INACTIVE status, and timezone-aware UTC created_at/updated_at. New portfolios
start ACTIVE. Only name and status can change through application operations;
identity, tenant, creditor, reference and creation time remain unchanged. A normalized
no-op returns the original entity, preserves updated_at and emits no mutation event.
The repr omits name and reference.

Names trim outer whitespace, preserve accents, reject Unicode control, formatting
and surrogate characters, and contain 1-255 characters. References first reject
non-ASCII and controls, then reuse tenancy normalization: casefold, outer trim,
1-100 characters, `[a-z0-9][a-z0-9._-]*`, no internal spaces. Rejecting non-ASCII
before casefold prevents Unicode confusables becoming technical ASCII references.
References identify source-system groupings; callers must not use personal or
financial information. Syntax validation cannot prove the purpose of a reference.
A reference is never proof of authorization.

Use cases depend on a typed PortfolioRepository protocol and explicit TenantContext;
the adapter returns entities and frozen PortfolioPage/PortfolioFilters DTOs, never
QuerySets. No generic repository, cross-tenant lookup or delete operation is added.
The trusted adapter validates scope but is not an authentication boundary: HTTP
mutations must keep authorized_operation open through business and audit commit;
operational callers must establish authorization explicitly.

## Physical PostgreSQL integrity and migrations

Conventional mandatory Django ForeignKeys retain navigation and PROTECT semantics.
Portfolio has a database UNIQUE `(tenant_id, creditor_id, external_reference)` and
UNIQUE `(tenant_id, creditor_id, id)` preparing NEG-23. Creditor receives the explicit
UNIQUE `(tenant_id, id)` required as the referenced key by PostgreSQL, although its
UUID primary key is already globally unique.

The reversible debts migration 0003 installs `portfolio_tenant_creditor_fk`:

```sql
ALTER TABLE debts_portfolio
ADD CONSTRAINT portfolio_tenant_creditor_fk
FOREIGN KEY (tenant_id, creditor_id)
REFERENCES tenancy_creditor (tenant_id, id)
ON DELETE RESTRICT ON UPDATE RESTRICT NOT DEFERRABLE;
```

The constraint is immediately checked and validated against existing rows (no NOT
VALID). It rejects cross-tenant INSERT/UPDATE, parent reassignment and referenced
creditor deletion even through SQL or ORM paths bypassing application validation.
The ordinary tenant FK also rejects nonexistent/deleted tenants. No cascades are
introduced. Status, nonempty name, canonical reference and timestamp order have
CHECK constraints; lengths/nullability are enforced by PostgreSQL field types.
The reference CHECK also explicitly excludes disallowed characters, avoiding the
trailing-newline ambiguity of regex end anchors on SQLite.

Django 5.2 does not model this ordinary composite FK. A vendor-aware RunPython DDL
operation installs/removes it without inventing ORM relationship state. Dependencies
ensure tenancy 0002 and debts 0002 have run first. Historical migrations are intact.
SQLite explicitly skips only the composite DDL: conventional FKs and application
checks remain, but it does not offer equivalent physical composite integrity or row
locking. Unsupported backends raise rather than silently receiving a false guarantee.
Integration tests verify pg_constraint, diagnostic constraint names, SQL/ORM attacks,
empty-database migration and populated NEG-21 roundtrips preserving customers,
CPF anchor, tenants, creditors, users, memberships, invitations, sessions and audits.

Reverse migration tests use disposable databases before adding portfolios. Removing
the model drops portfolio data; destructive production rollback with registered
portfolios is not an operational recommendation.

## Index decisions

`(tenant_id, created_at, id)` supports deterministic SQL page ordering.
`(tenant_id, creditor_id, status)` supports scoped creditor/status filters.
The conventional creditor FK retains its single-column index for parent protection
and global referential checks; a tenant-leading index cannot replace that access
path. A separate tenant-only index is omitted because existing tenant-leading
indexes cover it. The two unique indexes are required integrity keys, including
the deliberately redundant UUID-containing key for future composite references.
Status-only tenant filtering may sort; add another index only with workload evidence.
Offset pagination can shift under concurrent writes and becomes costly at deep offsets.

## Authorization, status and concurrency

Manager has portfolio:list/read/create/update; Operator has list/read. The existing
resolver enforces active User, Tenant and Membership, deny-by-default and no
staff/superuser bypass. Session authentication and CSRF protect mutations. Strict
serializers reject unknown/immutable fields; output uses an explicit allowlist.
Unknown list filters fail with 400; missing/foreign creditor filters yield the same
empty scoped page. Missing/foreign resources yield identical sanitized 404s.
Responses use no-store/private, never_cache and X-Correlation-ID. OpenAPI documents
all four operations, session/CSRF, filters, examples and 400/403/404/409/503 responses.

Mutations preserve lock order Tenant -> User -> Membership -> Creditor -> Portfolio.
The repository locks/revalidates the active Tenant, scopes the creditor and locks
it before writing. On updates, creditor_id is discovered by a scoped preliminary
read under the Tenant lock; the creditor is locked first, then the portfolio is
reloaded under lock, including its parent predicate. Tenant serialization aligns
with existing creditor inactivation, membership changes and tenant suspension.
No external calls run inside these transactions. Tenant-level serialization is a
throughput tradeoff retained from the existing architecture; removing it requires
a coordinated redesign of all authorization and business writers.

Create and INACTIVE -> ACTIVE require an active creditor under lock. An inactive
creditor still allows reads, rename and portfolio inactivation. An ACTIVE no-op does
not reactivate anything. Creditor inactivation never updates portfolios in bulk;
creditor reactivation leaves each portfolio's status unchanged. Operations committed
before parent inactivation remain historical valid operations; future eligibility
must check the current Tenant -> Creditor -> Portfolio chain.

PostgreSQL concurrency tests use independent connections, barriers/events and
pg_stat_activity lock evidence. They cover same/different creditor and tenant
creation, both commit orders for creditor inactivation versus create/reactivate,
suspension/revocation/demotion before mutation, and simultaneous changes to separate
portfolio fields without lost updates. Sleeps only pace catalog polling.

## Audit and errors

portfolio.create and portfolio.update use PORTFOLIO targets and new audit catalog
constraints via an additive migration. One mandatory event accompanies each real
mutation inside its transaction, including combined name/status changes. Events
store neither name nor reference, payload or free-text before/after data; no new
metadata shape is needed. Audit failure rolls back the mutation and returns 503.
An outer rollback removes both event and mutation; operational success logs run on
commit. Duplicate/inactive-parent denials are recorded after rollback with proven
tenant context and controlled reasons. Missing or external identifiers never become
unauthorized audit target IDs; unauthorized tenant attempts remain global events.
Explicit request.audit_action prevents Customer/Creditor misclassification.
Read-side domain/filter errors must not assume a write-side audit_action exists.

Only the expected named reference uniqueness violation maps to duplicate/409.
Unexpected integrity failures, including FK violations, remain sanitized 503s;
missing resources are 404, invalid inputs 400 and authorization/CSRF failures 403.
Audit denials remain best effort when audit storage is unavailable, following the
existing service. Database administrators can still alter/drop constraints: normal
DML privileges must not imply schema-owner privileges in deployment.

## Future integration and scope

NEG-23 can add Debt(tenant_id, creditor_id, portfolio_id) referencing the prepared
Portfolio key, while checking current parent eligibility for new debts. NEG-24
can reuse tenant/creditor-scoped get_by_external_reference, with authorization,
active-chain checks and transactional audit at its own composition boundary.
No Contract, Debt, import, classification, policy, monetary logic, hard deletion,
transfer, frontend, RLS or cryptographic CPF change is introduced. Before the pilot,
review database roles, RLS/retention and operational logging; this change does not
establish comprehensive regulatory compliance.
