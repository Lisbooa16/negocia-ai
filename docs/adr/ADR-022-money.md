# ADR-022 — Money e isolamento Decimal

Status: aceito. NEG-33.

Money é frozen/slotted, BRL e estrito quanto à escala fornecida. Zero negativo
é canonicalizado para zero positivo; exact_amount conserva seu contrato anterior.
A factory from_calculated quantiza uma vez com HALF_UP ou CEILING explícito.
Contextos completos com flags/traps vazios isolam inclusive DefaultContext mutável.
Centavos inteiros permitem cálculos posteriores sem contexto Decimal. Valores e
entradas inválidas não aparecem em repr ou erros. Sem migração dos campos existentes.

## Precedência de requisitos

O épico NEG-5 consultado contém uma proposta de Money com precisão integral e
conservação da diferença de conversão. A missão explícita desta entrega e os cards
NEG-33..37 determinam Money estrito em centavos e factory de arredondamento.
Foi aplicado o requisito explícito da missão, sem alterar os contratos de saldo
ou PaymentTerms. Não se introduziu um segundo modelo de quantia exata/resíduo.
