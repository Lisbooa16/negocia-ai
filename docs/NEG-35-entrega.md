# NEG-35 — Entrada e parcelamento

PaymentCalculator.calculate(discount, mode, installment_count, down_payment=None)
recalcula o desconto antes de usar os limites da mesma resolução. Entrada explícita
é Money; None distingue omissão de zero. PaymentPlan é frozen/slotted, contém o
desconto original revalidado, modalidade, entrada e tuple de parcelas Money.

CASH: uma parcela integral sem mínimos comerciais de entrada/parcela.
INSTALLMENTS: 2..24, respeitando máximo da política. Entrada mínima em centavos:
(total * pontos_base + 9999) // 10000. Residual dividido com divmod; primeiras
parcelas recebem os centavos restantes. PaymentLimits.evaluate(PaymentTerms)
valida o resultado final. Nenhum ajuste automático ou plano parcial.

Exemplos validados: R$100 em 3 → 33,34 / 33,33 / 33,33; R$100,01 com entrada
mínima 10% → 10,01; R$5.000 com 52% → 12 parcelas de R$200 sem entrada.

Validação real: 1280 testes unitários (37 novos); Ruff check/format, Mypy
(347 arquivos) e git diff --check aprovados. Sem migrations ou endpoints.

Revisão P2: coleção limitada antes de inspecionar pagamentos; checked_plan
revalida estrutura antes de calcular. Nenhum DTO construído é autoridade.
