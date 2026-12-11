# ADR-016 — Negotiation Policy Foundation

Status: Accepted. Date: 2026-12-10. Task: NEG-27.

## Domain and application boundary

The policy module owns an immutable NegotiationPolicy identity and independent
NegotiationPolicyVersion snapshots. Frozen, slotted Python dataclasses separate
identity from PolicyTerms and SelectionCriteria. PolicyAggregate returns identity
and latest registered revision; latest does not mean published or applicable.
Terms and criteria are omitted from aggregate/version repr. Names/references reject
controls, formatting characters and surrogates; references use existing ASCII
technical normalization, scoped uniquely by tenant and creditor. References must
not contain personal data; syntax cannot establish their business purpose.

CreatePolicy derives tenant and actor from TenantContext and creates enabled=true,
V1, DRAFT, published_at=null. Tenant, creditor, optional portfolio and reference
have no mutation operation. GetPolicy and ListPolicies return typed aggregates
and pages through PolicyRepository, never QuerySets. No generic save, delete,
publication, revision, matching, fallback or eligibility API is introduced.

portfolio_id=null is creditor-wide scope; a UUID restricts identity to that
portfolio. Multiple policies may share a scope, including equal priorities.
The model does not select between them. **No policy is applicable until it has a
published version.** enabled=true alone does not establish applicability.

## Commercial contracts

Percentages use percentage units (10.00 means 10%), Decimal, scale <=2,
0 <= minimum <= initial <= maximum <=99.99. Minimum down payment is 0..99.99.
Terms require 1..24 installments, positive minimum installment Decimal(18,2),
first payment 0..365 days, expiry 1..168 hours and BRL. There are no interest,
penalty, fee or arbitrary executable rule fields.

Single payment means one payment without a separate entry and is not subject
to minimum installment amount. max_installments=1 requires zero minimum entry,
although positive minimum installment amount remains mandatory in the schema.
Installment mode will mean 2..max_installments payments of remaining balance;
entry is additional, optional only when configured minimum entry is zero.
Amounts, entry, installments and cent distribution are not calculated here.

Criteria contain only optional inclusive overdue-day and outstanding-balance
limits. Days are strict integers in 0..2^31-1; amounts are positive finite
Decimal(18,2); both ranges require minimum <= maximum. Null means unbounded.
Future matching uses current outstanding_amount, never original_amount, and
business_date - due_date. No personal/sensitive/emotional criteria exist.

Priority is explicitly required, strict integer 0..1000, larger meaning higher
future priority. Draft effective_from/effective_until may be null; both present
require end > start. HTTP requires explicit timezone and normalizes to UTC.
Publication-time start resolution, nonretroactivity and selection are NEG-28+.

Pure exact-cent validation and Currency were extracted into modules.shared.domain.
Debts retains its original import paths and InvalidFinancialError contract through
compatibility exports/wrapping. Policy does not import debts domain. Decimal
canonicalization uses a local precision context without rounding invalid scale.
HTTP accepts decimal strings only, rejecting numeric JSON, exponent syntax,
booleans, NaN/infinity and excessive scale. Output uses two decimal places.

## PostgreSQL integrity and migration strategy

Policy and version use typed columns, UUIDs and ordinary PROTECT foreign keys,
including version.created_by to User. No generic financial JSON field is used.
New reversible policy migrations install physical validated, immediate,
ON UPDATE/DELETE RESTRICT composite FKs:

| Constraint | Relationship |
| --- | --- |
| policy_tenant_creditor_fk | Policy(tenant,creditor) → Creditor(tenant,id) |
| policy_tenant_creditor_portfolio_fk | Policy(tenant,creditor,portfolio) → Portfolio(tenant,creditor,id) |
| policy_version_tenant_policy_fk | Version(tenant,policy) → Policy(tenant,id) |

MATCH SIMPLE permits optional portfolio but the separate creditor FK always
checks creditor ownership. UNIQUE policy_reference_unique covers tenant/creditor/
external_reference; policy_tenant_id_unique supplies the version FK target.
policy_version_unique covers policy/version. CHECKs enforce reference/name,
timestamp order, numeric finite ranges (upper bounds also reject PostgreSQL NaN),
discount order, payment/entry compatibility, BRL, criteria, priority, actor and
publication-state null semantics. PUBLISHED requires non-null effective_from and
published_at >= created_at; this prepares schema integrity, not a publication API.

PostgreSQL numeric with fixed scale can round privileged direct SQL before CHECKs;
exact input-scale rejection is an application guarantee. Privileged SQL can also
modify snapshots/drop constraints. No triggers, WORM or RLS guarantee is claimed.
Schema migration does not change any historical migration or rewrite old data.
Audit 0012 extends action/target/result catalogs; policy migration depends on it.
Reverse/reapply tests use disposable databases without newly created policy data;
dropping policy tables would destroy that new data, so prefer forward fixes in
production. SQLite skips composite DDL and cannot prove locks/composite integrity.

Indexes support tenant/created_at/id paging, tenant/creditor/portfolio filters,
and tenant/enabled filters. Conventional parent FK indexes retain referential
access paths, except the redundant version.policy index: UNIQUE(policy,version)
already supplies its leading-column lookup and finding latest revision. Listing
uses count + bounded SQL page with latest-version subquery + one scoped snapshot
batch, avoiding unbounded loading and N+1. Deep offsets cost more and pages can
shift on concurrent inserts. No future published-selection index is anticipated.

## Authorization, transactions and audit

Manager has policy:create/list/read; Operator has list/read. Active User, Tenant
and Membership are required, without staff/superuser bypass. SessionAuthentication,
real CSRF, authorized_operation and explicit TenantContext are reused. The adapter
also authorizes direct callers; constructing a context grants no permission.

Global write lock order remains Tenant → User → Membership → Creditor → Portfolio
→ Policy → PolicyVersion. Preliminary authorization avoids unauthorized lock
attempts; authoritative authorization is repeated under locks. Active-chain and
relationship checks occur under those locks before insertion, with no network
calls. Tenant serialization coordinates with status/membership writers and incurs
the existing per-tenant throughput cost. Different tenants progress independently.

Root, V1 and mandatory policy.create SUCCESS audit commit in the same transaction.
Any insertion/audit/outer transaction failure removes all three; retries may reuse
the reference. Only named policy_reference_unique violations map to duplicate
409. Unexpected integrity/database errors remain sanitized 503, never duplicates.
Missing/foreign resources yield equivalent 404; inactive/incompatible authorized
parents yield 409. Historical reads allow inactive parents but not suspended tenants.

Audit targets POLICY with the actual root UUID and authorized actor/tenant;
correlation IDs reuse existing request context. Generic metadata contains only
the existing INTERNAL source, never commercial terms, values, names/references,
payload or personal data. Denials/failures use controlled reasons after rollback,
without unauthorized targets. Best-effort failure audit follows the existing
service; mandatory success audit fails closed. Success operational logging occurs
only on commit.

## HTTP and future integration

GET/POST /api/v1/tenants/{tenant_id}/policies/ and GET
/api/v1/tenants/{tenant_id}/policies/{policy_id}/ are the only operations.
Explicit response allowlists omit actor identity. Unknown fields in root/terms/
criteria and unknown/repeated list parameters fail with 400. Optional filters are
creditor_id, portfolio_id, enabled=true|false; offset defaults to 0, limit to 20,
maximum 100. Missing/foreign UUID filters return empty pages. Omitted portfolio_id
includes all scopes; there is no special null-scope filter. Responses are private,
no-store and correlated; production documentation restrictions remain unchanged.

NEG-28 adds revision/publication and enable/disable operations while preserving
snapshot immutability and locks. NEG-29/30 consume typed limits for validation;
NEG-31/32 add current-chain eligibility, published-version selection and explicit
conflict resolution. NEG-33 may evolve Money. No calculations, frontend, AI,
proposals, agreements, payments or additional infrastructure are introduced.
