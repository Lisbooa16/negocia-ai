# ADR-022 — Precisão monetária e conversão contratual

Status: aceito. NEG-33; atualizado pela correção P1 do PR #24.

## Decisão vigente

Money(amount: Decimal, currency: Currency) preserva integralmente o Decimal,
inclusive escala: 1.25998, 1.000 e 0.000001. É frozen/slotted, BRL, finito,
não negativo e limitado a 9999999999999999.99. Zero negativo é tornado positivo
preservando sua escala. Valores não aparecem no repr ou em mensagens de erro.

A propriedade cents é conversão EXATA: considera o expoente, aceita 1.000 como
100 centavos e rejeita qualquer fração não representável em centavos. Não arredonda.
from_cents continua recebendo inteiro estrito e produzindo representação com duas casas.

Money.to_payable(rounding=ROUND_HALF_UP) é a fronteira explícita. Retorna
MonetaryConversion(exact, payable, adjustment, rounding), imutável e sanitizado:

- exact: Money original, sem perda de precisão;
- payable: Money canônico com duas casas;
- adjustment: Decimal assinado, payable - exact;
- rounding: HALF_UP para total contratual; CEILING para mínimo de entrada.

Exemplos: 1.25998 → 1.26, ajuste +0.00002; 1.25414 → 1.25, ajuste -0.00414.
Uma nova quantização sempre parte do original exato. Não há double rounding,
saturação ou alteração silenciosa de input comercial. Pagável zero é permitido
no contrato de conversão; PaymentCalculator rejeita um total contratual zero.
A antiga factory interna from_calculated foi substituída por essa conversão que
conserva todas as informações. A branch ainda não publicada não tem migração de dados.

## Precisão e compatibilidade

exact_arithmetic usa coeficientes inteiros e expoentes para diferença e aplicação
de pontos-base, sem precisão/rounding/traps/flags globais. A quantização explícita
usa contexto Decimal completo e isolado, incluindo Emin/Emax e DefaultContext.
Ajuste assinado é Decimal: Money permanece não negativo.

exact_amount mantém assinatura, erros e escala estrita anterior. Saldo, snapshots,
PolicyTerms e PaymentTerms continuam com Decimal em centavos. Nenhum campo de
persistência foi migrado para Money e nenhum contrato HTTP foi alterado.

A correção segue a instrução mais recente do usuário e as revisões
[6303875766](https://github.com/Lisbooa16/negocia-ai/pull/24#pullrequestreview-6303875766)
e [6305051425](https://github.com/Lisbooa16/negocia-ai/pull/24#pullrequestreview-6305051425).
A convenção inicial desta sprint foi substituída pela precisão integral agora vigente.
