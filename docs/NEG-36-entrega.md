# NEG-36 — Payment Schedule

PaymentScheduler.generate(plan, first_payment_date) revalida plano/desconto e
usa a data comercial e PaymentLimits da mesma resolução. Retorna PaymentSchedule
ou PricingRejection, sem itens parciais. ScheduledPayment tem tipo, índice quando
parcela, Money e date. Valores e proveniência são preservados, entrada é separada.
ADR-023 documenta NO_ADJUSTMENT e âncora mensal sem drift.

Validação real: 1304 testes unitários aprovados (24 novos), Mypy (348 arquivos),
Ruff check/format e git diff --check aprovados. Cobertos dias 28..31, fevereiro,
mudança de ano, limite 0/365, CASH, entrada, 24 parcelas, fim de semana e overflow.
Sem migrations, endpoints ou persistência.

Correção P1 do PR #24: PaymentPlan.total agora é o total pagável explicitamente
convertido no NEG-35. O calendário conserva esses valores; sua implementação de
datas e âncora mensal foi preservada, sem nenhuma nova quantização.
