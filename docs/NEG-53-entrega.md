# NEG-53 — Obrigações vencidas

Implementados TolerancePolicy tipado, vínculo ApprovedTolerance imutável por acordo,
data comercial BUSINESS_TIME_ZONE e semântica inclusiva/exclusiva explícita.
Não há carência padrão. Sem regra aplicável, a obrigação não muda e o lote registra
`tolerance_policy_unavailable`. Aprovação/provisionamento operacional continuam
dependentes de decisão de negócio; nenhum endpoint/CLI fabrica uma regra.

`process_overdue_installments --limit 100 [--cursor UUID]` seleciona página estável
fora de locks e revalida cada obrigação em transação Tenant-first. PAID/terminal,
cobrança impeditiva, inbox pendente, fato/alocação ou divergência impedem classificação
indevida. Expiração local da cobrança não libera o scheduler. PENDING→OVERDUE
preserva vencimento/valor e grava regra, versão, evidência, auditoria e outbox no
mesmo commit. Reexecução não duplica o evento. AgreementLifecycle consolida o acordo;
pagamento tardio regulariza somente se não restarem atrasos, ou quita se todas as
obrigações estiverem integralmente alocadas e sem divergências impeditivas.

Não foi introduzido broker/scheduler adicional. A plataforma deverá agendar o
comando interno e persistir seu cursor; uma passagem completa termina com cursor
nulo e a próxima começa do início. Tamanho permitido: 1 a 1000. Falhas por item
não fazem uma varredura global transacional. Métricas JSON não contêm PII.

Testes cobrem fronteiras de data/carência, ano bissexto, regra ausente, versão
imutável, PAID, terminal, ambiguidade, rollback, reexecução, atraso remanescente,
regularização e concorrência observada no PostgreSQL nas duas ordens.
Resultados: [NEG-8](NEG-8-entrega.md). Procedimentos: [runbook](NEG-8-runbook.md).
Decisões: [ADR-027](adr/ADR-027-recoverable-payment-management.md).

Review PR #27: avaliação efetiva de atraso compartilhada com a consolidação e
bloqueio de pendências no escopo comprovável. Evidências no
[relatório de correções](NEG-8-PR27-correcoes.md).
