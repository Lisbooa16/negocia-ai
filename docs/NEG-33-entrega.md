# NEG-33 — Money Value Object

Money preserva Decimal e escala integral: 1.25998, 1.000 e 0.000001 são válidos.
BRL, tipo Decimal finito, faixa não negativa até MAX_AMOUNT e imutabilidade são
mantidos. cents converte exatamente conforme o expoente e rejeita frações de centavo.

A conversão explícita to_payable retorna MonetaryConversion com original exato,
valor pagável, ajuste assinado e modo. HALF_UP para contrato, CEILING para mínimos.
Erro e repr não contêm valores. exact_amount conserva integralmente os contratos
estritos de debts/policy. Ver ADR-022.

A revisão P1 do PR #24 substituiu a convenção inicial de Money em centavos.
Testes novos conferem escala preservada, cents com expoentes distintos, ajuste
positivo/negativo, bordas HALF_UP, imutabilidade e contexto Decimal/DefaultContext adverso.
Validação final e métricas reais: SPRINT-05-entrega.md.
Sem migrations, endpoints, operadores genéricos ou conversão de moeda.
