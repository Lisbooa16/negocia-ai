# NEG-37 — Pricing Validator

Implementada facade pura PricingValidator com FinancialAcceptance e
PricingRejection. Recebe PolicyResolution original e resultados tipados;
recalcula cada etapa pelos serviços existentes, com precedência determinística.
Proveniência compara tenant/dívida/credor/carteira, política/versão, termos,
versão de saldo, as_of, business_date, saldo e BRL. Não confia apenas no DTO.
Ver ADR-024 para integração futura com NEG-39/40/41/43/46.

Fluxo validado: saldo R$5.000 → 52% → R$2.400 → entrada zero → 12 × R$200 →
calendário mensal → aceitação exclusivamente financeira.
Testes adulteram desconto, líquido, abatimento, saldo, entrada, modalidade,
parcelas com soma preservada, datas, índices, tipos, duplicatas, ordem e versões.

Validação real: 1334 testes unitários aprovados (30 novos); Mypy (349 arquivos),
Ruff check/format e git diff --check aprovados. Integração integral em execução;
seus resultados finais serão registrados em SPRINT-05-entrega.md.
Sem migrations, endpoints, persistência, ofertas ou expiração.

Revisão final adicionou matriz de contratos/adulterações: 1368 unitários aprovados;
175 testes focados e 100% de linhas/branches no Money e domínio negotiation.
Nenhum P0/P1 encontrado; P2 de validação antecipada corrigidos em commit adicional.

Revisão P2 de pureza: timezone comercial carregado na inicialização do módulo,
sem carregar dados externos nas chamadas de cálculo. Regressão dedicada aprovada.
Suíte unitária final: 1369; testes novos: 176; Money/Pricing: 100% de cobertura.
