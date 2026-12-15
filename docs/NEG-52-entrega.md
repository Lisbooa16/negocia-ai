# NEG-52 — Inbox e conciliação financeira

Implementadas verificação tipada sobre bytes originais, inbox durável mínima,
fingerprint/conflito, deduplicação independente de transação financeira, fatos
append-only, decisões históricas, alocação integral única e projeção PAID separada
do cronograma. Um commit contém fatos, projeções, AgreementLifecycle, auditoria,
outbox e quitação/hold. Falha preserva o recebimento anterior recuperável.

Parcial/excedente/duplicado/estorno/moeda/conta/identidade incompatível e acordo
terminal preservam dinheiro e evidência, sem compensação automática. Eventos sem
correlação conservam fato/decisão pendente; eventos antigos não regridem quitação.
Consulta financeira recuperável usa o mesmo reconhecimento da inbox. Outbox
reutiliza AgreementCreated, oferece entrega fora de locks com tentativas limitadas
e receipt deduplicado para inicialização local. Destino externo padrão indisponível.

SettlementHold bloqueia abertura de nova negociação e elegibilidade/ofertas/aceite
da dívida quitada sem baixar seu saldo nem alterar semântica de acordo ativo.
Não há operação genérica de liberar o hold, estornar ou confirmar pagamento via API.

O callback `/api/v1/payments/webhooks/{provider}/` permanece 503 até integração
oficial autenticada, com corpo limitado e exceção CSRF apenas nessa fronteira.
Não se inventou assinatura/endpoint de fornecedor. O port interno é exercitado com
verifiers sintéticos exclusivamente nos testes; isso não homologa webhook real.

Evidências: testes de fluxo/SQL/races/recovery/API em `tests/integration/payments/`,
benchmarks de CASH/12/24/entrada e corridas nas duas ordens em `docs/benchmarks/`.
Resultados completos no [relatório NEG-8](NEG-8-entrega.md); operação no
[runbook](NEG-8-runbook.md) e decisões no [ADR-027](adr/ADR-027-recoverable-payment-management.md).

Review PR #27: validação de identidade comum a todos os eventos, pagamento final
preservado mesmo com divergência anterior e consulta financeira independente com
retomada auditada. Evidências no [relatório de correções](NEG-8-PR27-correcoes.md).

Segunda revisão: reavaliação persistente por acordo e worker `consolidations`
recuperam quitação após encerramento da pendência, com hold atômico e backfill dos
acordos antigos integralmente alocados. Ver [segunda revisão](NEG-8-PR27-segunda-revisao.md).
