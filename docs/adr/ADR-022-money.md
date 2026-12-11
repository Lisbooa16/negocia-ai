# ADR-022 — Money e isolamento Decimal

Status: aceito. NEG-33.

Money é frozen/slotted, BRL e estrito quanto à escala fornecida. Zero negativo
é canonicalizado para zero positivo; exact_amount conserva seu contrato anterior.
A factory from_calculated quantiza uma vez com HALF_UP ou CEILING explícito.
Contextos completos com flags/traps vazios isolam inclusive DefaultContext mutável.
Centavos inteiros permitem cálculos posteriores sem contexto Decimal. Valores e
entradas inválidas não aparecem em repr ou erros. Sem migração dos campos existentes.
