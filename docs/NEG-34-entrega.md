# NEG-34 — Discount Calculator

initial usa o desconto inicial da versão; requested valida o percentual nominal
com DiscountLimits.evaluate. A resolução SELECTED inteira é revalidada e preservada
em FinancialProvenance, incluindo saldo vigente, termos, IDs, versões e datas.

Líquido exato = saldo vigente × (10000 - desconto_pontos_base) × 10^-4.
Abatimento exato = saldo - líquido exato. Coeficientes inteiros e expoentes
preservam todas as casas, sem quantização ou contexto Decimal do caller.

R$0,01 com 50% retorna 0.005; com 99,99% retorna 0.000001, ambos aceitos nesta
etapa. A conversão para pagamento e eventual rejeição de pagável zero pertencem
exclusivamente ao NEG-35. R$5000 com 52% mantém líquido exato R$2400 e abatimento R$2600.

DiscountCalculation é imutável e sanitizado; rejeições comerciais contêm só motivo.
Corrupção estrutural gera exceção. checked_discount recalcula antes de consumir um DTO.
A revisão P1 do PR #24 removeu o arredondamento prematuro. Métricas finais no
relatório SPRINT-05-entrega.md. Sem persistência, oferta ou alteração de política.
