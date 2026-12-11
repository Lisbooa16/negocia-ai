# ADR-024 — Composição e revalidação do Pricing Engine

Status: aceito. NEG-37; atualizado pela correção P1 do PR #24.

PricingValidator.validate(resolution, discount, plan, schedule) revalida a resolução
original, estrutura e proveniência de todos os estágios. Recalcula usando os
mesmos serviços puros e compara integralmente os resultados, sem duplicar fórmulas.

Ordem: estrutura/proveniência → desconto exato → pagamentos/representações → calendário.
O desconto preserva saldo = abatimento exato + líquido exato. O plano preserva:

- líquido exato e total pagável HALF_UP;
- ajuste assinado = pagável - exato;
- abatimento pagável = saldo - total pagável;
- entrada mínima exata sobre o total pagável e mínimo contratual CEILING;
- conversão do mínimo com seu ajuste, entrada e distribuição determinística dos centavos.

A igualdade de PaymentPlan inclui ambas as MonetaryConversion completas e o
abatimento pagável. Alterações subcentavo, ajustes trocados ou mínimos adulterados
são detectados mesmo quando a soma das parcelas continua correta. Comparação do
calendário cobre tipo, índice, ordem, valor, data, âncora e quantidade.

PricingRejection contém só motivo controlado, preservando DiscountLimits e
PaymentLimits. Tipos ou estados estruturalmente corrompidos geram exceção sanitizada.
FinancialAcceptance oculta condições no repr e representa somente validação financeira.
Os novos DTOs também precisam de revalidação: construção frozen não é autorização.

Timezone comercial fixa é carregada na inicialização; as chamadas de cálculo
não carregam dados externos. Data comercial vem exclusivamente do snapshot NEG-32.
NEG-36 usa apenas os valores já pagáveis do plano, sem nova quantização.

NEG-39 avaliará elegibilidade, NEG-40 oferta inicial, NEG-41 contraproposta,
NEG-43 versionamento/validade e NEG-46 formalização. Essas operações deverão
revalidar identidade, autorização, saldo, política e versões sob locks Tenant-first
na transação de persistência, incluindo snapshots e auditoria obrigatória tipada.
Não se gera expires_at; offer_expiry_hours é distinto do prazo do primeiro pagamento.
Sem persistência, endpoint ou evento financeiro nesta facade pura.
