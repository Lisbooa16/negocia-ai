# NEG-46 — Formalização atômica e idempotente

Data: 13/12/2026. Implementação local no épico NEG-7; homologação separada.

Arquitetura e limites: [ADR-026](adr/ADR-026-atomic-agreement-management.md). Resultados, evidências, commits e riscos: [relatório consolidado](NEG-7-entrega.md).

| Critério | Status | Implementação | Teste/evidência | Limitação |
| --- | --- | --- | --- | --- |
| Agregado imutável, PENDING_PAYMENT/v1 e unicidade parcial | Implementado; suíte local aprovada | Agreement / agr_one_blocking_debt / agr_projection_guard | test_partial_unique_index_and_incomplete_transition_sql; test_compound_foreign_keys_reject_forged_scope | Sem homologação remota ou liberação pública |
| Uma transação para consentimento, acordo, cronograma, histórico, negociação, chave, auditoria e outbox | Implementado; suíte local aprovada | DjangoAgreementRepository.accept / agr_complete | test_formalization_atomic_and_immutable_receipt; test_commit_rejects_missing_components | Sem homologação remota ou liberação pública |
| Idempotência estável entre credenciais e chaves concorrentes | Implementado; suíte local aprovada | AgreementCommand / autenticação NEG-25 | test_concurrent_formalization_one_commit; test_hash_mismatch_and_duplicate_different_key | Sem homologação remota ou liberação pública |
| Tenant-first e revalidação contra escritores reais concorrentes | Implementado; suíte local aprovada | store.authenticated / Debt / resolução / sessão | test_security_and_close_both_lock_orders; test_formalization_real_financial_writers_both_orders; test_acceptance_against_counter_both_orders; test_acceptance_and_refresh_both_lock_orders | Sem homologação remota ou liberação pública |
| Gate PostgreSQL real, falha fechada e outbox durável mínima | Implementado; suíte local aprovada | DjangoActiveAgreementLookup / OutboxEvent | test_gate_real_and_failure_closed; test_full_rollback; test_counter_terms_acceptance_receipt_outbox_replay_end_to_end | Sem homologação remota ou liberação pública |
| Upgrade populado/reverse/reapply sem compromissos reais | Implementado; suíte local aprovada | migrations agreements 0001–0004, negotiation 0016–0017, audit 0021 | test_populated_neg6_upgrade_reverse_reapply | Sem homologação remota ou liberação pública |

Testes de acordo: `tests/integration/agreements/` e `tests/unit/agreements/`. Calendário e centavos reutilizam os testes financeiros do NEG-5, aprovados na suíte completa. Evidências em `.git/neg7-evidence/`, somente dados sintéticos; não constituem aprovação de CI.
