# NEG-47 — Cronograma contratual

Data: 13/12/2026. Implementação local no épico NEG-7; homologação separada.

Arquitetura e limites: [ADR-026](adr/ADR-026-atomic-agreement-management.md). Resultados, evidências, commits e riscos: [relatório consolidado](NEG-7-entrega.md).

| Critério | Status | Implementação | Teste/evidência | Limitação |
| --- | --- | --- | --- | --- |
| Copiar snapshot validado sem recálculo/quantização | Implementado; suíte local aprovada | validated_terms / Installment.bulk_create | test_formalization_atomic_and_immutable_receipt; test_schedule_and_local_measurements | Sem homologação remota ou liberação pública |
| CASH, entrada zero/positiva, parcelas residuais e soma exata | Implementado; suíte local aprovada | AcceptedPayment / AgreementTerms / agr_complete | test_schedule_and_local_measurements; testes anteriores Pricing Engine | Sem homologação remota ou liberação pública |
| Exato 1.25998, pagável 1.26 e ajuste +0.00002; ajuste negativo | Implementado; suíte local aprovada | campos Decimal separados | test_subcent_precision_preserved | Sem homologação remota ou liberação pública |
| Imutabilidade de valor, data, sequência e tenant | Implementado; suíte local aprovada | checks, FKs, triggers | test_sql_immutable; test_compound_foreign_keys_reject_forged_scope; test_commit_rejects_missing_components | Sem homologação remota ou liberação pública |
| R$5000 com 52%, 12 × R$200; 24 parcelas e entrada | Implementado; suíte local aprovada | snapshot NEG-6 preservado | test_schedule_and_local_measurements | Sem homologação remota ou liberação pública |

Testes de acordo: `tests/integration/agreements/` e `tests/unit/agreements/`. Calendário e centavos reutilizam os testes financeiros do NEG-5, aprovados na suíte completa. Evidências em `.git/neg7-evidence/`, somente dados sintéticos; não constituem aprovação de CI.
