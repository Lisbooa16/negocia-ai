# ADR-014 — Atomic CSV portfolio imports

Status: Accepted. Date: 2026-12-10. Task: NEG-24.

## Contract and limits

Synchronous CSV schema v1: UTF-8 with optional BOM, comma delimiter, conventional
quoted fields, LF or CRLF. Header order is exact:

```csv
cpf,full_name,contract_reference,debt_reference,original_amount,outstanding_amount,due_date
```

All fields are required. BRL is implicit. Amounts use positive decimal strings
with at most two places, without exponents or rounding; dates use YYYY-MM-DD.
CPF validity is mathematical, not civil identity verification. The example file
contains synthetic consumers and valid test check digits.

Default/hard upper bounds: 2 MiB file, 1,000 records, 100 returned errors and
1,024 characters per cell. Existing smaller domain bounds still apply. Settings
must be positive. The parser never changes process-global csv.field_size_limit.
Encoded tokens are bounded before csv.reader allocates decoded cells. Empty
internal lines, missing/extra columns, controls, embedded newlines, invalid UTF-8,
and values whose first non-whitespace character is =, +, - or @ are rejected.
No XLSX, ZIP, pandas, formula execution, raw-content report or permanent storage.

A dedicated in-memory upload handler is installed only on the import endpoint,
before session authentication can parse multipart during CSRF validation. It
rejects a second file, counts chunks and stops above the file limit. Multipart
Content-Length has an additional 64 KiB allowance. Production ingress must enforce
an equivalent request body cap of 2,162,688 bytes (or configured file limit plus
65,536); reject requests without supported body framing. Other uploads retain
their existing handlers. No disk spool is used. Memory is bounded but includes
the upload buffer, bytes, decoded text and up to 1,000 validated DTOs.

## Authorization and phases

Only active Manager Memberships receive debt:import and debt:import:read. The
import permission composes consumer, contract and debt creation; it is deliberately
not granted to Operators. No staff/superuser bypass. Session/CSRF, explicit
TenantContext, correlation IDs and private/no-store responses remain in force.

Session authentication and CSRF validation precede the business quota. The bounded
upload handler is installed before those checks, since CSRF may parse multipart.
Only POST requests with valid CSRF, tenant authorization and portfolio scope consume
Redis quota; GET, HEAD, OPTIONS and CSRF-rejected requests consume none. CSV decoding
and domain parsing still follow quota consumption. Any protection required before
CSRF must use a separate ingress limit rather than this business quota.
Rate limiting counts authorized attempts including replays; initial
defaults are 10 per actor and 30 per tenant per hour. Atomic Redis counters with
TTL use an independent portfolio-import namespace. Fail closed with 503 on Redis
failure, or 429 with Retry-After on quota exhaustion. No network calls take place
inside the financial transaction.

UTF-8/structure/domain validation and fingerprinting run before write locks.
The repository also authorizes direct callers, acquiring the existing Tenant →
User → Membership locks and revalidating active parent state. Tenant serialization
is shared with manual creation, balance updates and administrative mutations.
Existing same-category resource locks use sorted primary keys. Existing adapters
reacquire already owned locks; new rows have no competing visible identities.
Customers precede Portfolio, then Contract, Debt, initial snapshots and ImportBatch.
Tenants remain independent. This intentionally trades throughput within one
tenant for a simple bounded transaction and consistent authorization.

## Deduplication and financial preservation

Normalize through existing CPF, name, technical reference and monetary validators.
CPF fingerprints are queried only within the authorized tenant. Consumers and
contracts are resolved with scoped batched lookups and bounded local maps.
Counters count distinct consumers/contracts, rather than row occurrences.

An existing consumer retains its name and timestamps even if the CSV differs.
Conflicting normalized names for one CPF within a single file reject that file.
Contract identity is tenant + creditor + normalized reference; its consumer cannot
change. Debt identity uses the same scope and a debt reference. Duplicate debt
references within a file are rejected even if their rows match.

Existing debts are compared using contract, portfolio, original amount, currency,
due date and the validated initial V1 snapshot balance. The current balance is
never used as the original registration balance. Missing or invalid V1 produces
503 financial_state_unavailable, without repair. Matching debts are skipped,
including SETTLED/CANCELLED states, preserving all current fields and history.
Persisted conflicts reject the entire file with 409. No UpdateDebtBalance call.

## Atomicity, idempotency and audit

Customer/Contract/Debt adapters retain mandatory create audits and initial snapshot
invariants. Their nested transactions share the outer authorization transaction.
All creations, initial snapshots, completed ImportBatch and mandatory import.complete
audit commit together. Failure rolls back every record and frees the key. Failures
are audited after rollback with controlled reasons and the proven tenant context.
No submitted names, CPF, references, amounts, idempotency keys, fingerprints or
raw file content enter reports or audit metadata.

ImportBatch is a frozen domain entity and completed-only ORM record. PostgreSQL
enforces tenant/portfolio/key uniqueness, a non-deferrable composite parent FK,
positive actor/row count, nonnegative consistent counters, valid fingerprint/key/
schema/status and timestamp order. Existing composite FKs and V1 OPEN are preserved.
Privileged SQL can still mutate records; no RLS or immutability triggers are added.
SQLite does not prove composite integrity or concurrency.

Idempotency-Key follows existing technical-reference normalization. Exact file
bytes are HMAC-SHA-256 protected using the verified CPF key with domain separation:

```text
negocia-ai:portfolio-csv:v1\0 + key_version + \0 + tenant_uuid_bytes
    + portfolio_uuid_bytes + exact_file_bytes
```

The key anchor is never initialized/rotated by import. The key version is stored;
fingerprints use compare_digest and are never exposed. Future key rotation must
explicitly address old identities and replay verification together. SECRET_KEY and
the rate-limiter secret are not file-fingerprint keys.

Parsing precedes authoritative replay lookup: malformed files return 400 even for
an existing key. A valid different file returns 409; identical bytes return the
original batch with 200 and no new success events. Active authorization and parent
state are rechecked even on replay. New imports return 201. BOM/newlines/format
changes alter the fingerprint; a new key still allows domain deduplication.
Failures reserve no key. PostgreSQL uniqueness is the persistent safeguard;
Redis does not store idempotency results.

## Operational cost and future work

Each created entity retains its own audit and invariant checks, so queries grow
with entity count. Benchmark results and validation evidence live in the delivery
report. Do not increase the 1,000-row limit without revisiting transaction duration,
memory and tenant contention. Larger batches may require an asynchronous queue,
controlled temporary storage and a separately designed lifecycle. This change adds
none of those capabilities and does not implement balance updates or consumer repair.
