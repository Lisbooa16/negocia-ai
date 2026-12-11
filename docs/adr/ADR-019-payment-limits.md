# ADR-019 — Limites de pagamento

Status: aceito. Escopo: NEG-30.

## Contratos

`PaymentLimits` é um Value Object Python puro, frozen e slotted, com igualdade
por valor. Recebe `max_installments` (1..24), `min_installment_amount`
(Decimal(18,2) positivo), `min_down_payment_pct` (0..99,99),
`first_payment_max_days` (0..365) e `offer_expiry_hours` (1..168).
Reutiliza integer, exact_amount e percentage. Configuração inválida lança
InvalidPolicyError. max_installments=1 exige percentual de entrada zero,
mas mantém a obrigatoriedade do valor mínimo positivo no schema.

`PolicyTerms.payment_limits` reconstrói o contrato dos campos existentes.
PolicyTerms delega suas invariantes de pagamento e canonicalização ao contrato;
construtor, asdict, serializers, adapters, constraints e snapshots não mudam.
Não há campo persistido adicional nem migration.

`PaymentTerms(mode, total_amount, down_payment_amount, installments, currency)`
representa valores já calculados. Requer PaymentMode e Currency.BRL explícitos,
Decimal finito, total positivo, entrada não negativa e parcelas positivas.
A coleção deve ser tuple com 1..24 elementos. Quantidade vem exclusivamente de
len(installments). A coleção é validada antes dos valores monetários; nenhuma
lista é convertida ou coleção truncada. CASH requer um elemento e INSTALLMENTS
pelo menos dois. Falha estrutural lança InvalidPolicyError na construção.
Nenhum valor inválido é arredondado: escala superior a dois, inclusive zeros
finais, é rejeitada. As quantias são canonicalizadas para duas casas.

## Avaliação e precedência

`evaluate(object)` retorna PaymentDecision imutável, com accepted bool estrito.
Sucesso tem reason=None; rejeição exige PaymentRejectionReason. Não armazena
input bruto. Receber outro tipo ou termos estruturalmente inválidos retorna
INVALID_PAYMENT_TERMS. O avaliador revalida a estrutura antes das regras.
Erros de modalidade/quantidade/moeda na construção são estruturais, portanto
não precisam de motivos comerciais separados.

A primeira falha vence, nesta ordem determinística:

1. Estrutura, incluindo modalidade, moeda, quantidade absoluta e valores.
2. CASH: entrada separada não zero → INVALID_DOWN_PAYMENT.
3. INSTALLMENTS: política exclusivamente à vista → INSTALLMENTS_NOT_ALLOWED;
   quantidade acima do limite configurado → INSTALLMENT_LIMIT_EXCEEDED.
4. INSTALLMENTS: entrada igual/superior ao total → INVALID_DOWN_PAYMENT;
   percentual insuficiente → DOWN_PAYMENT_BELOW_MINIMUM.
5. INSTALLMENTS: qualquer parcela abaixo do mínimo → INSTALLMENT_BELOW_MINIMUM.
6. Soma divergente → TOTAL_MISMATCH.

CASH exige um pagamento igual ao total; ignora mínimo por parcela e percentual
de entrada. INSTALLMENTS exige residual positivo e 2..max_installments parcelas,
com entrada adicional, que não conta como parcela. Entrada é opcional quando o
percentual mínimo é zero. Parcelas podem ter valores diferentes; cada uma é
avaliada, nunca apenas a média. Entrada não está sujeita ao mínimo por parcela.
Uma entrada mais 24 parcelas é permitida. Não há juros, taxas ou ajustes.

## Precisão exata

Após exact_amount canonicalizar, os dígitos do Decimal representam centavos.
A conversão para int usa a tupla de dígitos, sem multiplicar Decimal no contexto
global. Somamos inteiros Python de tamanho arbitrário, inclusive quando a soma
intermediária supera Decimal(18,2). Não há tolerância de um centavo.
O percentual canonicalizado fornece basis points. Comparamos exatamente:

`entrada_centavos * 10000 >= total_centavos * percentual_basis_points`.

A base é o total negociado informado, após desconto; não há acesso ao saldo ou
valor original da dívida. Para total 999,99 e mínimo 10%, entrada 99,99 é
insuficiente e 100,00 atende. Não calculamos o valor mínimo monetário da entrada.
Traps Inexact/Rounded, precisão e arredondamento globais não afetam a avaliação,
e o contexto global não é modificado.

## Prazos independentes

`evaluate_first_payment_days(object)` aceita inteiro estrito >=0 e limite
inclusivo configurado. INVALID_FIRST_PAYMENT_DAYS identifica tipo/faixa inválida;
FIRST_PAYMENT_DEADLINE_EXCEEDED identifica limite comercial excedido.
Zero é o mesmo dia comercial de referência. O primeiro pagamento é a entrada,
quando positiva, senão a primeira parcela, ou o integral em CASH.

`evaluate_offer_expiry_hours(object)` aceita inteiro estrito >=1 e máximo
configurado inclusivo. Retorna INVALID_OFFER_EXPIRY ou OFFER_EXPIRY_LIMIT_EXCEEDED.
Não consulta relógio nem calcula datas/expiração. Duração da oferta é distinta
da vigência da política. Aceitação financeira não implica aceitação dos prazos.

## Exemplo executável

Execute com `uv run python` na raiz (ou cole o bloco no interpretador):

```python
import sys

sys.path.insert(0, "src")
from decimal import Decimal
from modules.policy.domain.payment_limits import PaymentLimits, PaymentRejectionReason
from modules.policy.domain.payment_terms import PaymentMode, PaymentTerms
from modules.shared.domain.currency import Currency

limits = PaymentLimits(24, Decimal("50"), Decimal("10"), 15, 48)
terms = PaymentTerms(
    PaymentMode.INSTALLMENTS,
    Decimal("5000"),
    Decimal("500"),
    (Decimal("450"),) * 10,
    Currency.BRL,
)
assert limits.evaluate(terms).accepted
assert limits.evaluate_first_payment_days(15).accepted
assert limits.evaluate_offer_expiry_hours(48).accepted
assert limits.evaluate_offer_expiry_hours(49).reason is (
    PaymentRejectionReason.OFFER_EXPIRY_LIMIT_EXCEEDED
)
cash = PaymentTerms(
    PaymentMode.CASH,
    Decimal("1"),
    Decimal("0"),
    (Decimal("1"),),
    Currency.BRL,
)
assert limits.evaluate(cash).accepted
```

## Limites e consumidores futuros

Nenhuma aprovação autoriza oferta ou negociação. Não há seleção de política,
publicação, vigência, tenant, autenticação, consulta de dívida ou infraestrutura.
Versões históricas podem reproduzir decisões, sem autorizar novas ofertas.
NEG-31/32 selecionarão políticas e resolverão conflitos. NEG-35 calculará entrada,
residual, parcelas e centavos; NEG-36 determinará datas; NEG-37 combinará desconto,
pagamentos e calendário; NEG-43 tratará expiração efetiva. Não são antecipados.
Uma política válida pode não permitir uma proposta viável; nada é corrigido
silenciosamente. Não há Money VO completo, models, tabelas, endpoints ou eventos.
