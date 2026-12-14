# NEG-48 — Ciclo de vida

Data: 13/12/2026. Implementação local no épico NEG-7; homologação separada.

Arquitetura e limites: [ADR-026](adr/ADR-026-atomic-agreement-management.md). Resultados, evidências, commits e riscos: [relatório consolidado](NEG-7-entrega.md).

| Critério | Status | Implementação | Teste/evidência | Limitação |
| --- | --- | --- | --- | --- |
| Matriz completa, seis estados e terminais sem reabertura | Implementado; suíte local aprovada | Agreement.transition / agr_projection_guard | test_transition_matrix_requires_scoped_trusted_facts; test_transition_replay_and_historical_receipt | Sem homologação remota ou liberação pública |
| Evidência específica, escopo, versão, instante e regra aprovada | Implementado; suíte local aprovada | TransitionEvidence / TransitionAuthority | test_evidence_rejections; test_stale_version_and_regressive_clock | Sem homologação remota ou liberação pública |
| Versão unitária, histórico, chave, replay e auditoria atômica | Implementado; suíte local aprovada | DjangoAgreementLifecycle / TransitionCommand | test_transition_replay_and_historical_receipt; test_transition_rollback_on_audit_failure; test_concurrent_transition_expected_version_and_replay | Sem homologação remota ou liberação pública |
| Ausência de fonte real mantém operação bloqueada | Implementado; suíte local aprovada | UnavailableTransitionAuthority; nenhum endpoint de estado | test_transition_replay_and_historical_receipt; test_terms_and_detail_endpoints | Sem homologação remota ou liberação pública |
| Sem baixa financeira ou pagamentos simulados; gate após transição terminal | Implementado; suíte local aprovada | serviço de ciclo não modifica Debt | test_transition_replay_and_historical_receipt; test_terminal_transition_and_new_negotiation_both_orders | Sem homologação remota ou liberação pública |

Ativação operacional de transições financeiras: **bloqueada**. Autoridade padrão indisponível. NEG-8 deverá autenticar fatos de pagamento/conciliação; quebra, carência, autoridade de cancelamento e tratamento de pagamentos parciais exigem decisões aprovadas. Não há defaults de negócio.

Testes de acordo: `tests/integration/agreements/` e `tests/unit/agreements/`. Calendário e centavos reutilizam os testes financeiros do NEG-5, aprovados na suíte completa. Evidências em `.git/neg7-evidence/`, somente dados sintéticos; não constituem aprovação de CI.
