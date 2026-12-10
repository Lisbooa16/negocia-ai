# ADR-013 — Versioned Debt Balance Updates and Idempotency

Status: Accepted. Date: 2026-12-10. Task: NEG-26.

## Domain and state machine

Debt remains a frozen Python dataclass. An immutable BalanceUpdateCommand creates
a new Debt with dataclasses.replace and a new DebtBalanceVersion. Only
outstanding_amount, status, balance_version and updated_at change. Currency,
original amount, dates, references and relationships remain unchanged.

| Transition | Balance | Controlled reasons |
| --- | --- | --- |
| OPEN → OPEN | Positive and different; may increase above original | BALANCE_CORRECTION, CREDITOR_BALANCE_UPDATE |
| OPEN → SETTLED | Exactly zero | SETTLEMENT_CONFIRMED |
| OPEN → CANCELLED | Derived from locked debt, unchanged | CREDITOR_CANCELLATION, INVALID_DEBT |

SETTLED and CANCELLED are terminal, including requests for the same state with
a new key. Administrative settlement records an authorized declaration; it does
not mean Negocia AI processed a payment. EXTERNAL is a Manager's declared source,
not authenticated integration evidence. Cancellation omits amount; HTTP rejects
even explicitly null amount. Cancelled debts must be excluded by future
negotiation eligibility rules. No payment, agreement, interest or discount is created.

## Atomic operation and authorization

BalanceRepository exposes apply_update and list_versions, without generic save
or history edit/delete. Use cases validate context, UUID, command and pagination.
The adapter also authorizes direct callers: constructing TenantContext cannot
authorize a financial write. HTTP keeps authorized_operation open through commit;
the adapter's nested composition reuses the same transaction's authorization locks.

Managers have debt:balance:update; Managers and Operators have debt:history:read.
Tenant, User and Membership must be active. No staff/superuser bypass exists.
Session authentication, CSRF, server correlation IDs and private/no-store responses
reuse existing security. Authorization is preliminary and revalidated under locks.

Lock order is Tenant → User → Membership → Debt. Parent links are immutable;
Creditor, Portfolio and Contract need no extra locks. Inactive creditors/portfolios
allow administrative updates and history without reactivation or eligibility
changes. Suspended tenants deny both. No network calls occur inside locks.

Snapshot insertion, projection update and mandatory debt.balance.update SUCCESS
audit commit atomically. The audit target is DEBT with the actual debt UUID.
Snapshot/projection/audit failure and outer rollback undo all writes and free the
key. Existing on_commit logging emits success only after commit.

## Versioning and consistency

V1 remains INITIAL_REGISTRATION with null previous values and reason. Later
versions require previous OPEN state and positive balance, resulting balance and
status, MANUAL/EXTERNAL source, controlled reason, reference and actor. No redundant
previous_currency is stored. Decimal(18,2), finite bounds, local Decimal context
and scale rejection are reused. HTTP accepts decimal strings only; zero parsing
is enabled for update inputs while registration remains positive by default.

A new key requires expected_version equal to the locked projection version. It
is a strict integer in 1..2^63−1. Stale requests and increment overflow return
409 version_conflict without exposing driver errors. Before a new transition,
the latest snapshot must match Debt version, balance, currency and status. Missing
or divergent history yields 503 financial_state_unavailable and a technical alert
with only the debt UUID. No automatic repair occurs. New UTC timestamps are at
least the projection and latest snapshot timestamps.

## Persistent idempotency and historical replay

PostgreSQL UNIQUE(debt_id,external_update_reference) scopes keys per debt. Standard
NULL uniqueness permits initial snapshots without a key. Technical references
reuse trim/lowercase/ASCII normalization, at most 100 characters, without personal
data. Redis is not the idempotency store.

After authorization and Debt locking, the adapter checks existing keys before
version and terminal-state validation. Typed-field comparison includes
expected_version = original_snapshot.version−1, requested status, normalized
amount where applicable, source and reason. No hash is needed. Decimal values
4500, 4500.0 and 4500.00 have identical intent. Cancellation intent omits amount;
replay never derives it from the current projection. Actor, time and correlation
are excluded from intent.

A matching key returns HTTP 200, replayed=true and the original historical
snapshot, even after later updates or termination. It changes no projection,
timestamps, history or mutation audit and preserves the original actor. Another
authorized Manager may replay it. Different intent returns 409 idempotency_conflict.
New operations return HTTP 201 and replayed=false.

New OPEN requests equal to current balance return 409 no_change after version
comparison. Rejected requests do not reserve keys. Only committed operations have
persistent replay, so a valid retry after rollback can proceed.

## Physical integrity, errors and limits

Additive debts migration 0006 preserves V1 and all composite FKs, especially
balance_tenant_debt_fk. Existing uniqueness, finite bounds, currency/status,
reference and actor checks remain. New CHECKs cover source/reason catalogs,
previous finite values, initial nulls, later required fields and previous OPEN
state, reason/status compatibility, cancellation preservation and actual OPEN
changes. Explicit IS NOT NULL clauses prevent PostgreSQL UNKNOWN from accepting
missing update data. Audit migration 0008 evolves its action and result catalog.

PR #15 review follow-up: debts migration 0007 strengthens balance_version_fields
to require status OPEN for V1, matching direct domain construction as well as
the initial() factory. It does not rewrite financial records or restrict terminal
states on V2+. Existing invalid terminal V1 data causes migration validation to
fail rather than being silently repaired. Regression tests reject SETTLED/zero
and CANCELLED/zero or positive V1 snapshots and verify migration preservation of
valid initial history with later settlement/cancellation snapshots.

Version, idempotency, transition and no-op conflicts explicitly map to existing
AuditReason.BUSINESS_RULE_VIOLATION; state/persistence failures map to
PERSISTENCE_FAILURE. HTTP codes distinguish the business cases. Failure/denial
audit occurs after rollback with proven context and no amounts, payloads or
technical keys. Unexpected DatabaseError returns sanitized 503
persistence_unavailable; arbitrary IntegrityError never becomes an idempotency
conflict. AuditUnavailableError retains the specific audit_unavailable response.

Append-only is an application-port guarantee. Privileged ORM/SQL can edit data,
break projection equality or drop constraints; this is not WORM storage.
Cross-table equality is maintained transactionally. numeric(18,2) can round
excessive direct SQL scale; application boundaries reject it before persistence.
No triggers or RLS are introduced. Tenant locks serialize tenant writes, with a
throughput cost, while distinct tenants progress independently. Offset pages can
shift under insertion; deep offsets cost more. Role restrictions, RLS and retention
remain pilot decisions.

## Migrations and future integration

Apply migrations before serving new code. Empty-schema application and populated
NEG-23 reverse/reapply tests preserve V1 and other records before later versions
exist. Schema rollback after V2+ can lose previous fields or fail the old
INITIAL_REGISTRATION-only constraint. It is incompatible with new financial data;
do not use it as a production rollback procedure. Prefer forward fixes and backups.

NEG-24 can reuse immutable commands and the atomic port with an authorized actor
and deterministic operation keys. Imports must not overwrite existing balances
through creation, manufacture expected_version or treat EXTERNAL as authentication.
Batch orchestration is outside scope. Future NEG-39/NEG-46 work must preserve
terminal states, optimistic versions, financial history and atomic audit when
composing eligibility/financial flows; no generic projection writes are provided.

Tests cover pure domain validation, HTTP security and historical replay,
independent PostgreSQL connections with observed lock waits and both commit
orders, distinct-tenant progress, exact constraint diagnostics, injected failures,
outer rollback/key reuse and populated schema reverse/reapply. Actual results
are recorded in docs/NEG-26-entrega.md.
