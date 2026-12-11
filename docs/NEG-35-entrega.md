# NEG-35 — Entrada, conversão contratual e parcelamento

PaymentCalculator revalida o desconto e deriva os limites da mesma versão.
Converte o líquido exato UMA VEZ a total pagável com HALF_UP e preserva no plano:

- exact_total / conversion.exact;
- total / conversion.payable;
- conversion_adjustment / conversion.adjustment (Decimal assinado);
- payable_discount = saldo - pagável;
- minimum_down_payment_exact, minimum_down_payment_payable e conversão do mínimo.

Exemplo integrado: saldo 14.60 e desconto 91.37% → exato 1.25998 → pagável 1.26,
ajuste +0.00002. Com 91.41% → exato 1.25414 → pagável 1.25, ajuste -0.00414.
As duas identidades financeiras são preservadas. Pagável zero é rejeitado nesta etapa.

Entrada mínima exata = total PAGÁVEL × percentual; a conversão CEILING preserva
esse exato e produz mínimo em centavos. R$100,01 × 10% = 10.001 → mínimo 10.01.
Entrada omitida usa mínimo pagável. Entrada explícita deve ser representável
exatamente em centavos; nenhuma fração é arredondada. 1.000 equivale exatamente a
1.00 na fronteira, enquanto 1.000001 é rejeitado.

CASH: uma parcela integral, entrada zero, sem mínimos comerciais de entrada/parcela.
INSTALLMENTS: 2..máximo da política (até 24), entrada adicional, residual positivo.
Divisão em centavos com divmod; primeiras parcelas recebem os centavos restantes.
PaymentTerms e PaymentLimits.evaluate validam o contrato final sem regras duplicadas.
Nenhum ajuste automático, plano parcial, juros ou taxas. Ver ADR-022/024 e relatório
SPRINT-05-entrega.md para validações finais e os commits adicionais da correção P1.
