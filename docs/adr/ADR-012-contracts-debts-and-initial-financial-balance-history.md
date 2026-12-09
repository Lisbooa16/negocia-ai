# ADR-012 — Contracts, Debts and Initial Financial Balance History

Status: Accepted. Date: 2026-12-09. Task: NEG-23.

## Domain and application boundary

The existing debts module owns Contract, Debt and DebtBalanceVersion. These are
frozen, slotted Python dataclasses with UUID identifiers and UTC timestamps.
Contract belongs to a tenant, creditor and customer. Debt belongs to a tenant,
creditor, contract and portfolio; its customer is derived through Contract. No
customer identifier is duplicated on Debt. References reuse Portfolio's ASCII
normalization (trim, lowercase, technical syntax, maximum 100 characters).
References and financial amounts are omitted from repr and generic audit data.

Contract has no financial total or lifecycle status. Debt contains original and
outstanding amounts, BRL currency, date-only due_date, financial status and balance
version. New debts are OPEN at version 1. OPEN requires positive outstanding
amount; SETTLED requires zero; CANCELLED permits a nonnegative historical balance.
Original amount always remains positive. Outstanding may exceed original: imported
balances need not equal principal, and registration calculates no interest.
Past/future dates are accepted without claiming negotiation eligibility. Technical
timestamps use UTC; future commercial date calculations follow America/Sao_Paulo.

Typed repository protocols expose create, scoped get by ID/reference and SQL pages;
Debt's creation port is explicitly create_with_initial_version. Six use cases
validate input before calling ports. No generic save, update, delete, status
transition, balance mutation, history endpoint or financial calculation is exposed.
Snapshots have no mutation port or endpoint. Privileged ORM/SQL can still change
them: this is an application append-only contract, not an anti-tampering database.

## Exact monetary values

Use Decimal exclusively and numeric(18,2), from 0.01 to 9999999999999999.99 for
registration. The small shared monetary validator rejects floats, integers,
booleans, NaN/sNaN, infinities, negatives, overflow and supplied scales above two
decimal places. It canonicalizes to two places inside a fresh Decimal Context,
independent of the process's ambient precision/traps. It performs no arithmetic
business operations and does not anticipate the complete NEG-33 Money object.

HTTP parsing is separate: bounded ASCII decimal strings only, no numeric JSON,
whitespace, thousands separator, exponent or coercion before validation. Output
amounts are strings with two places. Explicit OpenAPI field schemas communicate
this contract. Domain input may use a finite Decimal with nonnegative exponent;
HTTP rejects exponent notation before conversion.

PostgreSQL CHECKs enforce both lower and finite upper bounds. PostgreSQL orders
numeric NaN above finite numbers, so the upper-bound conjunction explicitly rules
out special values rather than relying on positivity. numeric(18,2) itself rejects
infinities and overflow with SQLSTATE 22003; named CHECKs reject NaN. Separate
CHECKs enforce currency, status, status/balance consistency, positive versions,
timestamp order and canonical references. Tests isolate the other invariants and
check exact constraint diagnostics, avoiding masked failures.

PostgreSQL numeric(18,2) may round excessive input scale before CHECK evaluation.
Scale rejection is guaranteed at domain/application/HTTP boundaries, **not** for
privileged direct SQL. A DecimalField alone does not guarantee rejection of
excessive SQL input scale. SQL owners can bypass application history/projection
consistency or drop constraints; no triggers, RLS or role deployment changes are
introduced here.

## Physical relational integrity

Conventional mandatory Django FKs retain PROTECT and navigation. Additive debts
migration 0004 introduces models, CHECKs, indexes and referenced UNIQUE keys;
0005 adds these validated, NOT DEFERRABLE PostgreSQL FKs with RESTRICT on both
UPDATE and DELETE:

| Constraint | Child columns → parent columns |
| --- | --- |
| contract_tenant_creditor_fk | Contract(tenant, creditor) → Creditor(tenant, id) |
| contract_tenant_customer_fk | Contract(tenant, customer) → Customer(tenant, id) |
| debt_tenant_creditor_fk | Debt(tenant, creditor) → Creditor(tenant, id) |
| debt_tenant_contract_fk | Debt(tenant, creditor, contract) → Contract(tenant, creditor, id) |
| debt_tenant_portfolio_fk | Debt(tenant, creditor, portfolio) → Portfolio(tenant, creditor, id) |
| balance_tenant_debt_fk | DebtBalanceVersion(tenant, debt) → Debt(tenant, id) |

Customer receives UNIQUE(tenant,id); Contract UNIQUE(tenant,creditor,id); Debt
UNIQUE(tenant,id). Contract and Debt references each have independent
UNIQUE(tenant,creditor,external_reference). Snapshot uniqueness is (debt,version).
Existing Creditor/Portfolio keys and portfolio_tenant_creditor_fk remain intact.
The direct creditor composite FK on Debt also documents that direct relationship.

DDL is reversible and conditioned on backend, following NEG-22. SQLite skips only
composite DDL and is not evidence of equivalent tenant integrity, exact numeric
round-trips or concurrency. Unsupported vendors fail explicitly. Historical
migrations remain unchanged. Populated NEG-22 migration tests compare customers,
CPF anchor, portfolios, creditors, tenants, users, memberships, invitations,
sessions and audits over rollback/reapplication without new financial records.
Production destructive rollback with financial data is not an operational procedure.

## Indexes and query contract

Contract and Debt each index (tenant,created_at,id) for deterministic SQL pages.
Contract indexes (tenant,customer); its reference uniqueness index already has
(tenant,creditor) as prefix. Debt indexes (tenant,contract),
(tenant,portfolio,status), (tenant,status,due_date); its reference unique supports
creditor filtering. Single-column conventional parent FK indexes remain useful
for parent protection and reverse joins. Snapshot's unique(debt,version) supports
history access; no redundant debt-only index is added beyond Django's FK default.
Tenant-only indexes are omitted. Composite UUID uniqueness is intentional as a
referenced relational key, despite globally unique UUID primary keys.

Lists use scoped SQL count and offset/limit, stable created_at/id order, default 20,
maximum 100. Debt customer filtering joins Contract with explicit tenant scope;
no per-row loading is needed. Unknown filters, malformed UUIDs, invalid dates and
reversed intervals fail. Foreign/missing selectors return identical empty pages.
Deep offsets have cost and pages can shift under concurrent insertions; cursor
pagination or extra indexes require workload evidence.

## Authorization and lock ordering

Manager has contract:list/read/create and debt:list/read/create; Operator has
list/read. Existing SessionAuthentication, CSRF, active user/tenant/membership,
deny-by-default and no staff/superuser bypass are preserved. All queries require
explicit TenantContext; adapters are trusted persistence ports, not authentication
boundaries. HTTP must hold authorized_operation open through business commit.
Operational callers must prove authorization before constructing context.

Global lock order: Tenant → User → Membership → Creditor → Customer → Portfolio →
Contract → Debt → DebtBalanceVersion. Contract creation locks Tenant, scoped
Creditor, scoped Customer and revalidates status before inserting. It needs no
CPF HMAC lookup because an authorized Customer UUID is sufficient.

Debt creation discovers creditor_id from a tenant-scoped Contract lookup under
Tenant lock. It then locks Creditor, scoped Portfolio and Contract in global order,
rechecks relationships and active parents, and derives creditor_id server-side.
Both referenced resources must be proven in scope before reporting incompatibility.
External IDs receive sanitized 404 without discovering their owning tenant.
Existing records remain administratively readable after parent inactivation.

Tenant serialization coordinates existing status and authorization writers and is
an intentional throughput tradeoff. No network call runs inside the locks.
Concurrency tests use independent connections, barriers/events and pg_stat_activity
lock evidence, with both commit orders for resource inactivation, suspension,
membership revocation and demotion. Administrative changes in these ordering tests
follow the existing Tenant-first transaction protocol; existing adapter tests cover
their business rules. Reference uniqueness races preserve one winner and one
duplicate per creditor, allowing the same reference in distinct creditors/tenants.

## Atomic history and audit

Debt, initial DebtBalanceVersion and mandatory debt.create audit are inserted in
one transaction. Snapshot exactly reproduces balance, currency, status and version;
occurred_at is registration time and actor_id follows the administrative identity.
Snapshot failure, audit failure or outer rollback removes all three. Contract and
its mandatory contract.create event likewise commit together. No on_commit is used
for history or audit persistence; existing on_commit logs report committed success.

The current Debt row is a projection; application atomicity maintains agreement
with its snapshot. Composite FKs alone do not enforce financial equality between
tables. NEG-26 must retain atomic projection/version/audit writes under the same
lock order and introduce its transitions and sources explicitly. NEG-24 can reuse
scoped get_by_external_reference, validation and creation ports with its own
authorization composition. This release adds neither balance updates nor imports.

Audit catalog/target CHECKs evolve in new audit migration 0007. Events contain only
actor, proven tenant, action/outcome, target UUID, correlation ID, UTC time and
controlled reason; no amount, CPF, fingerprint, reference or payload. Explicit
request.audit_action prevents method-based classification. Duplicate denials are
recorded after rollback; external resource denials have no external target;
unauthorized tenant attempts remain global. Audit failure and unexpected integrity
return sanitized 503. Only the named expected reference UNIQUE maps to 409.
All HTTP responses, including errors, use no-store/private and correlation IDs.

Residual risks: coarse Tenant locking limits write throughput; privileged SQL can
alter snapshots or bypass projection consistency; SQLite is not a financial
production backend; reference syntax cannot detect a caller placing personal data
in a technical field. Database role separation and RLS/retention remain pilot
review topics. This delivery does not claim comprehensive regulatory compliance.
