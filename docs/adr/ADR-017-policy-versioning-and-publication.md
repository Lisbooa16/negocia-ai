# ADR-017 ? Policy versioning and publication

Status: Accepted. Date: 2026-12-10. Task: NEG-28.

## Identity and immutable commercial snapshots

NEG-27 was merged through PR #18 (011dc6e); this delivery extends that module.
Policy identity, tenant, creditor, portfolio, external reference and name have no
update port. Only enabled and updated_at change on the root. Each revision is a
complete immutable snapshot, numbered by the server. latest_version retains its
original meaning: latest registered revision, even when DRAFT or scheduled.

The only persisted lifecycle transition is DRAFT ? PUBLISHED. Publication updates
only status, published_at and a previously null effective_from; it preserves
creator, content, dates originally configured and all earlier rows. No version
PATCH/DELETE, cancellation, scheduler or temporal status mutation exists.

## Explicit publication and validity

CreateVersionCommand requires strict expected_latest_version and complete typed
PolicyTerms/SelectionCriteria. Missing optional criteria are unbounded, never copied
from a prior snapshot. The latest version comparison happens after locking the
root, with no automatic retry. Integer overflow fails with version_limit_reached.

Only the latest DRAFT can be published. An injectable UTC clock is sampled once
under the locks. Null start resolves to that instant; an explicit start is
preserved. Require created_at <= published_at <= effective_from and an exclusive
end greater than start. A stale draft needs a new revision, never date repair.
Each new publication starts strictly after every previous publication, including
scheduled ones. Equal starts and insertion between scheduled publications fail.

Validity uses [effective_from, effective_until). Choose the latest publication
whose start is <= as_of, then test its end. Never filter expired publications
before finding the candidate: an earlier publication cannot revive. Future
publications and drafts do not displace the current version. Disabled roots yield
no candidate; reactivation preserves all dates. enabled is the current root state,
not a historical reconstruction of past enable/disable transitions. The pure effective_version
function validates one history, rejects ambiguous identities/order and requires
explicit UTC. This is temporal resolution of one policy, not debt eligibility.

The repository's internal lookup scopes tenant/policy/status/start, orders by
start descending and applies LIMIT 1 before checking expiry. SQL window checks
reject corrupt chronological metadata without hydrating an unbounded history.
The candidate and root are hydrated and validated. Inactive parents are allowed
for historical administrative reads; future eligibility must validate the active
chain separately. No global policy selection is exposed.

## Authorization, transactions, concurrency and idempotence

Manager receives policy:version:create, policy:version:publish, policy:manage;
Manager/Operator receive policy:version:read. Existing membership/session/CSRF
checks and explicit TenantContext remain. Staff/superuser flags and consumer
sessions grant no bypass. Direct repository callers are reauthorized too.

Global lock order: Tenant ? User ? Membership ? Creditor ? Portfolio ? Policy ?
PolicyVersion. Preliminary resource lookup is tenant scoped; relationships and
active states are revalidated under locks. Root serialization prevents two
revisions using one expected value, publish/create races, duplicate publication
and publication/status races. Existing tenant serialization also coordinates
suspension, membership revocation and parent deactivation; it limits throughput
within a tenant, while different tenants proceed independently. No network calls
occur inside the business transaction.

Creating a revision, publishing or changing enabled commits the mutation, root
timestamp and mandatory audit together. Audit or persistence failure rolls back
every change, including when an enclosing transaction rolls back. HTTP responses
leave the outer authorized transaction before being returned to the client.

Publication replay is keyed by version UUID. Current tenant/user/membership/role
and scope are checked before replay; published snapshots can be replayed despite
newer revisions, disabled roots or inactive parents. Replay does not sample the
clock, mutate any timestamp or emit another SUCCESS. An unchanged enabled value
has the same no-op behavior. Disabling is allowed with inactive parents; enabling
and creating drafts require active parents; new publication additionally requires
the root enabled.

Audit maps policy.version.create/publish explicitly to POLICY_VERSION and
policy.status.change to POLICY. Authorized actor, tenant, target and correlation
are preserved, without commercial data or creator identity in API responses.
Denials/failures are recorded after rollback, without unauthorized target IDs.
Known persisted-domain hydration failures now become sanitized 503
policy_state_unavailable, including NEG-27 root/detail/list reads (P3).

## PostgreSQL constraints and migrations

Additive policy 0003 strengthens pv_publication_state with nonretroactivity,
keeps pv_effective_order and every previous financial/identity/composite FK
constraint, adds conditional pv_published_start_unique. Its partial unique index on
(policy, effective_from) also serves the tenant-scoped temporal lookup through
a backward scan; no redundant publication index is added. Existing
UNIQUE(policy,version) serves revision reads. Audit 0013 expands action/target/
result catalogs; policy 0003 depends on it. No historical migration is edited,
no incompatible data is silently rewritten.

Per-row CHECKs and unique start cannot enforce immutable content or all
cross-row ordering against privileged SQL. Normal application operations enforce
those invariants with domain checks and locks; no WORM/triggers/RLS claim is made.
SQL window metadata validation adds fail-closed detection, not tamper prevention.
A migration reverse/reapply is tested on disposable populated NEG-27 databases.
Reversing the audit catalog after new events exist can fail due to old CHECKs;
never delete audit history to enable rollback. Prefer forward repairs.

## HTTP contract and next steps

Five operations are added under /api/v1/tenants/{tenant_id}/policies/{policy_id}/:
POST/GET versions/, GET versions/{version_id}/, POST
versions/{version_id}/publish/, PATCH status/. Version listing is SQL-paginated
by version DESC, offset >= 0, limit default 20/max 100, optional DRAFT/PUBLISHED.
Unknown/repeated query parameters and unknown request fields are rejected.
Publication accepts only an empty object; status accepts only a JSON boolean.
Tenant/policy/version are scoped simultaneously; foreign and absent UUIDs yield
an equivalent 404. Responses remain private/no-store and correlated.

NEG-29/30 can consume typed immutable financial limits, NEG-31/32 can combine
individual temporal resolution with chain eligibility and candidate precedence.
Offers must retain the version identity/snapshot used for their decision.
Calculations, debt matching, conflict resolution, existing-offer cancellation,
payments, frontend, AI and scheduled-publication cancellation remain out of scope.


## Review follow-up ? coherent administrative version reads (P2)

PostgreSQL READ COMMITTED takes a new snapshot for each statement. A plain atomic
block cannot make a previously hydrated policy.updated_at coherent with a later
history check or make enabled coherent with a later effective-version selection.
A valid concurrent publication could otherwise be reported as corrupt history.

list_versions, get_version and get_effective_version now retain the existing
authorized_operation Tenant ? User ? Membership locks from before reading the
root through validation, counting/paging and final version selection. The read
permission is unchanged; write=True here requests the existing lock boundary,
not a mutation or a new permission. Authorization is revalidated under locks.
All normal policy publishers, revision creators and enabled writers take the same
Tenant lock, so none can commit between these read statements. No isolation-level
change, retry, weakened integrity check or new lock ordering is introduced. This
works inside enclosing transactions too; locks remain until the owning commit.

The tradeoff is explicit: these administrative version reads serialize with
other locked operations in the same tenant, including one another. The critical
section remains bounded in application memory and contains no network calls.
SQL chronology scans still cost proportionally to history size and should be
monitored as histories grow. Privileged SQL bypassing the application lock
protocol remains outside the guarantee. Different tenants remain independent.

Six PostgreSQL regressions exercise list/detail/effective reads against publish
and disable. Events coordinate a writer exactly after root hydration, before
history validation. Independent connections and pg_stat_activity lock evidence
prove the writer waits; the read returns the coherent pre-commit state, and a
subsequent read observes the committed publication or disabled state.
