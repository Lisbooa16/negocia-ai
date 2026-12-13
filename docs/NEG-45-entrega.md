# NEG-45 — Aceite explícito

Data: 13/12/2026. Implementação local no épico NEG-7; homologação separada.

Arquitetura e limites: [ADR-026](adr/ADR-026-atomic-agreement-management.md). Resultados, evidências, commits e riscos: [relatório consolidado](NEG-7-entrega.md).

| Critério | Status | Implementação | Teste/evidência | Limitação |
| --- | --- | --- | --- | --- |
| Comando estrito, confirmação true, UUIDs, versões, schema e hash | Implementado; suíte local aprovada | AcceptOfferCommand / AcceptView | test_contracts.py; test_api_rejects_untrusted_acceptance; test_api_nonobjects_and_missing_fields | Sem homologação remota ou liberação pública |
| Termos canônicos do servidor, SHA-256 e precisão | Implementado; suíte local aprovada | AgreementTerms / validated_terms | test_canonical_roundtrip_and_field_order; test_subcent_precision_preserved | Sem homologação remota ou liberação pública |
| Revalidação, titularidade, validade e ausência de inferência | Implementado; suíte local aprovada | validated_terms / authenticated | test_revalidation_rejects_stale_acceptance; test_wrong_revision_and_option_do_not_authorize; test_isolation_and_historical_ownership | Sem homologação remota ou liberação pública |
| Consentimento append-only e atomicidade com acordo/parcelas | Implementado; suíte local aprovada | Consent / agr_complete | test_full_rollback; test_commit_rejects_missing_components; test_sql_immutable | Sem homologação remota ou liberação pública |
| Replay reautenticado e intenção divergente | Implementado; suíte local aprovada | AgreementCommand / accept | test_formalization_atomic_and_immutable_receipt; test_revocation_blocks_replay_and_receipt | Sem homologação remota ou liberação pública |

Testes de acordo: `tests/integration/agreements/` e `tests/unit/agreements/`. Calendário e centavos reutilizam os testes financeiros do NEG-5, aprovados na suíte completa. Evidências em `.git/neg7-evidence/`, somente dados sintéticos; não constituem aprovação de CI.
