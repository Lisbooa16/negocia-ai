# NEG-51 — Cobranças Pix recuperáveis

Implementados agregado tipado, estados explícitos, configuração versionada, reserva
durável, comando idempotente, índice impeditivo, trabalho com lease/tentativas,
consulta antes de criação, chave externa estável e finalização com fencing.
Autenticação, consulta histórica/replay, CSRF, quotas e respostas private/no-store
reutilizam NEG-25/NEG-6/NEG-7. O request é objeto vazio com Idempotency-Key UUID;
campos financeiros, recebedor e payload não objeto são recusados.

GET histórico reautentica e omite Pix quando expirado, pago, inválido ou inelegível.
Expiração confirmada pelo provedor é distinta da solicitada. Nova chave não libera
cobrança substituta, inclusive após expiração/cancelamento local. Timeout e rollback
após efeito externo recuperam a mesma referência. Operações de rede recusam atomic
externo e acontecem fora de locks. Auditoria/outbox obrigatórias acompanham reserva.

Rotas sob `/api/v1/consumer/`: POST
`agreements/{agreement}/installments/{installment}/charges/`, GET
`payments/charges/{charge}/` e `agreements/{agreement}/payment-status/`.
POST: 201 utilizável, 200 replay, 202 ambíguo; erros 400/403/404/409/413/429/503.

Testes: test_flow, test_payment_api, test_payment_boundaries, test_payment_failures,
test_payment_integrity, test_payment_races e test_payment_recovery em
`tests/integration/payments/`. Cenários incluem revogação, titularidade, concorrência,
timeout após sucesso, crash, audit rollback, worker antigo e confirmação antes da
resposta. Métricas e checks finais estão no [relatório NEG-8](NEG-8-entrega.md).

Emissão real e regras de elegibilidade/antecipação/ordem/atraso permanecem bloqueadas
por adapters indisponíveis até aprovação. Não existe Pix real ou fake selecionável
em runtime. Detalhes: [ADR-027](adr/ADR-027-recoverable-payment-management.md).

Review PR #27: orçamento da consulta financeira separado da recuperação de emissão;
pendências correlacionadas não bloqueiam obrigações sem relação. Evidências no
[relatório de correções](NEG-8-PR27-correcoes.md).
