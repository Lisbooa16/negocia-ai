import hmac
from datetime import UTC, datetime
from uuid import UUID, uuid4

from modules.debts.domain.contract import Contract
from modules.debts.domain.customer import Customer
from modules.debts.domain.exceptions import (
    FinancialRelationshipError,
    FinancialStateUnavailableError,
    PortfolioNotFoundError,
)
from modules.debts.domain.import_batch import ImportBatch, ImportResult, ImportStatus
from modules.debts.domain.import_errors import ImportFailureError
from modules.debts.domain.import_row import ImportRow
from modules.debts.domain.monetary_amount import Currency
from modules.debts.infrastructure.django import models
from modules.debts.infrastructure.repositories.django_balance_repository import snapshot_entity
from modules.debts.infrastructure.repositories.django_contract_repository import (
    DjangoContractRepository,
)
from modules.debts.infrastructure.repositories.django_customer_repository import (
    DjangoCustomerRepository,
)
from modules.debts.infrastructure.repositories.django_debt_repository import DjangoDebtRepository
from modules.debts.infrastructure.repositories.django_portfolio_repository import (
    DjangoPortfolioRepository,
)
from modules.debts.infrastructure.security.cpf_hmac import cpf_hmac
from modules.debts.infrastructure.security.hmac_cpf_fingerprinter import verify_key
from modules.identity.infrastructure.security.audit import security_event
from modules.identity.infrastructure.security.authorized_operation import authorized_operation
from modules.tenancy.application.tenant_context import TenantContext, require_context


def entity(row: models.ImportBatch) -> ImportBatch:
    values = {name: getattr(row, name) for name in ImportBatch.__dataclass_fields__}
    values["status"] = ImportStatus(values["status"])
    return ImportBatch(**values)


class DjangoImportRepository:
    """Tenant serialization protects resolution and commit, including direct callers."""

    def portfolio(self, context: TenantContext, portfolio_id: UUID):
        require_context(context)
        row = models.Portfolio.objects.filter(tenant_id=context.tenant_id, pk=portfolio_id).first()
        if row is None:
            raise PortfolioNotFoundError("Portfolio not found")
        return row

    def get(self, context: TenantContext, portfolio_id: UUID, batch_id: UUID) -> ImportBatch:
        require_context(context)
        if context.actor_id is None:
            raise ImportFailureError("permission_denied", 403)
        with authorized_operation(
            context.actor_id, str(context.tenant_id), "debt:import:read", write=False
        ):
            self.portfolio(context, portfolio_id)
            row = models.ImportBatch.objects.filter(
                tenant_id=context.tenant_id, portfolio_id=portfolio_id, pk=batch_id
            ).first()
            if row is None:
                raise ImportFailureError("not_found", 404)
            return entity(row)

    def commit(
        self,
        context: TenantContext,
        portfolio_id: UUID,
        key: str,
        fingerprint: str,
        version: str,
        rows: tuple[ImportRow, ...],
    ) -> ImportResult:
        require_context(context)
        if context.actor_id is None:
            raise ImportFailureError("permission_denied", 403)
        with authorized_operation(
            context.actor_id, str(context.tenant_id), "debt:import", write=True
        ):
            portfolio = self.portfolio(context, portfolio_id)
            parents = DjangoPortfolioRepository()
            parents._active_creditor(parents._lock_creditor(context, portfolio.creditor_id))
            if portfolio.status != "ACTIVE":
                raise FinancialRelationshipError("Inactive portfolio")
            secret, current_version = verify_key()
            if current_version != version:
                raise ImportFailureError("customer_identity_unavailable", 503)
            existing = models.ImportBatch.objects.filter(
                tenant_id=context.tenant_id, portfolio_id=portfolio_id, idempotency_key=key
            ).first()
            if existing:
                if existing.fingerprint_key_version != version or not hmac.compare_digest(
                    existing.content_fingerprint, fingerprint
                ):
                    raise ImportFailureError("idempotency_conflict", 409)
                return ImportResult(entity(existing), True)
            now = datetime.now(UTC)
            # Bounded local maps and scoped batched lookups; never global identity searches.
            identities = {
                r.cpf.digits: (r, cpf_hmac(secret, version, context.tenant_id, r.cpf)) for r in rows
            }
            customers: dict[str, models.Customer | Customer] = {
                c.cpf_fingerprint: c
                for c in models.Customer.objects.filter(
                    tenant_id=context.tenant_id,
                    cpf_fingerprint__in=[v[1] for v in identities.values()],
                )
            }
            contracts: dict[str, models.Contract | Contract] = {
                c.external_reference: c
                for c in models.Contract.objects.filter(
                    tenant_id=context.tenant_id,
                    creditor_id=portfolio.creditor_id,
                    external_reference__in={r.contract_reference for r in rows},
                )
            }
            debts = {
                d.external_reference: d
                for d in models.Debt.objects.filter(
                    tenant_id=context.tenant_id,
                    creditor_id=portfolio.creditor_id,
                    external_reference__in={r.debt_reference for r in rows},
                )
            }
            snapshots = {
                s.debt_id: s
                for s in models.DebtBalanceVersion.objects.filter(
                    tenant_id=context.tenant_id,
                    debt_id__in=[d.id for d in debts.values()],
                    version=1,
                )
            }
            # Validate every persisted conflict before the first creation.
            for r in rows:
                customer = customers.get(identities[r.cpf.digits][1])
                contract = contracts.get(r.contract_reference)
                if contract and (customer is None or contract.customer_id != customer.id):
                    raise ImportFailureError("record_conflict", 409)
                debt = debts.get(r.debt_reference)
                if debt:
                    snapshot = snapshots.get(debt.id)
                    try:
                        if snapshot is None:
                            raise ValueError("Missing initial snapshot")
                        initial = snapshot_entity(snapshot)
                        if (
                            initial.currency != debt.currency
                            or initial.occurred_at != debt.created_at
                        ):
                            raise ValueError("Invalid initial snapshot scope")
                    except ValueError:
                        raise FinancialStateUnavailableError() from None
                    if (
                        contract is None
                        or debt.contract_id != contract.id
                        or debt.portfolio_id != portfolio_id
                        or debt.original_amount != r.original_amount
                        or debt.currency != Currency.BRL
                        or debt.due_date != r.due_date
                        or initial.outstanding_amount != r.outstanding_amount
                    ):
                        raise ImportFailureError("record_conflict", 409)
            created_customers = created_contracts = created_debts = 0
            # Only lock existing customers before Portfolio; nested adapters reacquire
            # already held locks under the tenant serialization boundary.
            list(
                models.Customer.objects.select_for_update()
                .filter(tenant_id=context.tenant_id, pk__in=[c.id for c in customers.values()])
                .order_by("pk")
            )
            for _, (r, digest) in sorted(identities.items()):
                if digest not in customers:
                    customers[digest] = DjangoCustomerRepository().create(
                        context, Customer.create(context.tenant_id, r.full_name, digest, version)
                    )
                    created_customers += 1
            models.Portfolio.objects.select_for_update().get(
                pk=portfolio_id, tenant_id=context.tenant_id
            )
            contract_rows = {r.contract_reference: r for r in rows}
            list(
                models.Contract.objects.select_for_update()
                .filter(tenant_id=context.tenant_id, pk__in=[c.id for c in contracts.values()])
                .order_by("pk")
            )
            for reference, r in sorted(contract_rows.items()):
                if reference not in contracts:
                    customer = customers[identities[r.cpf.digits][1]]
                    contracts[reference] = DjangoContractRepository().create(
                        context,
                        Contract.create(
                            context.tenant_id, portfolio.creditor_id, customer.id, reference
                        ),
                    )
                    created_contracts += 1
            list(
                models.Debt.objects.select_for_update()
                .filter(tenant_id=context.tenant_id, pk__in=[d.id for d in debts.values()])
                .order_by("pk")
            )
            list(
                models.DebtBalanceVersion.objects.select_for_update()
                .filter(tenant_id=context.tenant_id, pk__in=[s.id for s in snapshots.values()])
                .order_by("pk")
            )
            for r in sorted(rows, key=lambda r: r.debt_reference):
                if r.debt_reference not in debts:
                    DjangoDebtRepository().create_with_initial_version(
                        context,
                        contracts[r.contract_reference].id,
                        portfolio_id,
                        r.debt_reference,
                        r.original_amount,
                        r.outstanding_amount,
                        Currency.BRL,
                        r.due_date,
                    )
                    created_debts += 1
            batch = ImportBatch(
                uuid4(),
                context.tenant_id,
                portfolio.creditor_id,
                portfolio_id,
                key,
                fingerprint,
                version,
                "v1",
                ImportStatus.COMPLETED,
                len(rows),
                created_customers,
                len(identities) - created_customers,
                created_contracts,
                len(contract_rows) - created_contracts,
                created_debts,
                len(rows) - created_debts,
                context.actor_id,
                now,
                datetime.now(UTC),
            )
            models.ImportBatch.objects.create(
                **{n: getattr(batch, n) for n in batch.__dataclass_fields__}
            )
            security_event(
                "import.complete",
                actor_id=context.actor_id,
                tenant_id=context.tenant_id,
                resource_id=batch.id,
                mandatory=True,
            )
            return ImportResult(batch, False)
