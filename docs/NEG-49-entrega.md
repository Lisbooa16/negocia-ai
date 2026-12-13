# NEG-49 — Comprovante e termos

Data: 13/12/2026. Implementação local no épico NEG-7; homologação separada.

Arquitetura e limites: [ADR-026](adr/ADR-026-atomic-agreement-management.md). Resultados, evidências, commits e riscos: [relatório consolidado](NEG-7-entrega.md).

| Critério | Status | Implementação | Teste/evidência | Limitação |
| --- | --- | --- | --- | --- |
| JSON v1 de registros imutáveis; estado separado | Implementado; suíte local aprovada | receipt_payload / get | test_formalization_atomic_and_immutable_receipt; test_terms_and_detail_endpoints | Sem homologação remota ou liberação pública |
| Hash/schema/soma/cronograma verificados; corrupção falha fechada | Implementado; suíte local aprovada | AgreementTerms.restore / receipt_payload | test_corruption_fails_closed_without_repair | Sem homologação remota ou liberação pública |
| Acesso histórico com credencial renovada e titularidade atual | Implementado; suíte local aprovada | authenticated / scope; sem filtro OPEN | test_historical_receipt_after_debt_closure_and_creditor_change; test_isolation_and_historical_ownership; test_revocation_blocks_replay_and_receipt | Sem homologação remota ou liberação pública |
| CSRF, quota existente, allowlist, erros e no-store | Implementado; suíte local aprovada | NegotiationView / ConsumerView / novas views | test_api_acceptance_receipt_replay_csrf; test_api_rejects_untrusted_acceptance; testes de fronteira NEG-25/NEG-6 | Sem homologação remota ou liberação pública |
| PDF/assinatura/envio externo fora do escopo | Implementado; suíte local aprovada | somente JSON, sem integrações adicionais | rotas read-only e ausência de endpoint genérico | Sem homologação remota ou liberação pública |

Testes de acordo: `tests/integration/agreements/` e `tests/unit/agreements/`. Calendário e centavos reutilizam os testes financeiros do NEG-5, aprovados na suíte completa. Evidências em `.git/neg7-evidence/`, somente dados sintéticos; não constituem aprovação de CI.
