from django.db import migrations

KEYS = (
    (
        "debts_contract",
        "contract_tenant_creditor_fk",
        "tenant_id, creditor_id",
        "tenancy_creditor",
        "tenant_id, id",
    ),
    (
        "debts_contract",
        "contract_tenant_customer_fk",
        "tenant_id, customer_id",
        "debts_customer",
        "tenant_id, id",
    ),
    (
        "debts_debt",
        "debt_tenant_creditor_fk",
        "tenant_id, creditor_id",
        "tenancy_creditor",
        "tenant_id, id",
    ),
    (
        "debts_debt",
        "debt_tenant_contract_fk",
        "tenant_id, creditor_id, contract_id",
        "debts_contract",
        "tenant_id, creditor_id, id",
    ),
    (
        "debts_debt",
        "debt_tenant_portfolio_fk",
        "tenant_id, creditor_id, portfolio_id",
        "debts_portfolio",
        "tenant_id, creditor_id, id",
    ),
    (
        "debts_debtbalanceversion",
        "balance_tenant_debt_fk",
        "tenant_id, debt_id",
        "debts_debt",
        "tenant_id, id",
    ),
)


def forward(apps, schema_editor):
    vendor = schema_editor.connection.vendor
    if vendor == "postgresql":
        for table, name, columns, parent, targets in KEYS:
            schema_editor.execute(
                f"ALTER TABLE {table} ADD CONSTRAINT {name} FOREIGN KEY ({columns}) "
                f"REFERENCES {parent} ({targets}) ON DELETE RESTRICT ON UPDATE RESTRICT NOT DEFERRABLE"
            )
    elif vendor != "sqlite":
        raise NotImplementedError("Financial composite integrity supports PostgreSQL only")


def reverse(apps, schema_editor):
    vendor = schema_editor.connection.vendor
    if vendor == "postgresql":
        for table, name, *_ in reversed(KEYS):
            schema_editor.execute(f"ALTER TABLE {table} DROP CONSTRAINT {name}")
    elif vendor != "sqlite":
        raise NotImplementedError("Financial composite integrity supports PostgreSQL only")


class Migration(migrations.Migration):
    dependencies = [("debts", "0004_contract_debt_debtbalanceversion_and_more")]
    operations = [migrations.RunPython(forward, reverse)]
