# ADR-018 — Limites comerciais de desconto

Status: aceito. Escopo: NEG-29.

## Decisão

`DiscountLimits` é um Value Object Python puro, imutável e com slots, pertencente
ao domínio policy. Concentra a validação dos três descontos e sua ordenação:
`0.00 <= minimum_pct <= initial_pct <= maximum_pct <= 99.99`.
Os limites são inclusivos e podem ser iguais. Os números representam unidades
de porcentagem: `Decimal("10")` significa 10%, não 0,10%.

`PolicyTerms.discount_limits` reconstrói o objeto a partir dos campos existentes.
O construtor, `dataclasses.asdict`, persistência e contratos HTTP de PolicyTerms
continuam com os mesmos campos; não há campo adicional, migration ou endpoint.
O desconto inicial vem exclusivamente de `version.terms.discount_limits.initial_pct`.
Cada snapshot histórico conserva sua configuração e suas decisões reproduzíveis.

## Precisão e erros

A função de domínio `percentage` reutiliza `shared.domain.decimals.exact_amount`,
sem dependência circular. Somente Decimal finito, não negativo e com escala de
até duas casas é aceito. `Decimal("10.000")` é rejeitado. Tipos alternativos,
NaN, sNaN, infinitos e valores acima de 99,99 também são rejeitados.
Valores válidos são canonicalizados para duas casas usando o contexto local
independente já existente; nenhum percentual inválido é arredondado.
Notação exponencial do Decimal é avaliada por valor e escala; a proibição
textual existente no HTTP não foi alterada.

Configuração inválida lança `InvalidPolicyError`, preservando os erros existentes.
Solicitação inválida retorna `INVALID_PERCENTAGE` antes de comparar os limites
comerciais. Depois vêm `BELOW_MINIMUM` e `ABOVE_MAXIMUM`.
Não há clamp: solicitar 60% com máximo 50% produz rejeição.

`DiscountDecision` é imutável e valida sua construção: sucesso contém percentual
válido e nenhum motivo; rejeição contém enum controlado e nenhum percentual.
Não guarda entrada inválida. Percentuais e limites são omitidos dos repr novos.

## Uso executável

Execute com `uv run python` na raiz:

```python
import sys

sys.path.insert(0, "src")
from decimal import Decimal
from modules.policy.domain.discount_limits import DiscountLimits, DiscountRejectionReason

limits = DiscountLimits(Decimal("5"), Decimal("10"), Decimal("50"))
assert limits.initial_pct == Decimal("10.00")
accepted = limits.evaluate(Decimal("35"))
assert accepted.accepted and accepted.percentage == Decimal("35.00")
rejected = limits.evaluate(Decimal("60"))
assert not rejected.accepted and rejected.percentage is None
assert rejected.reason is DiscountRejectionReason.ABOVE_MAXIMUM
assert limits.evaluate(Decimal("100")).reason is DiscountRejectionReason.INVALID_PERCENTAGE
```

## Consequências e limites

Aceitação valida somente o percentual; não autoriza oferta ou negociação.
Seleção, tenant, autorização, publicação, vigência e elegibilidade da dívida
pertencem aos consumidores. Não há consulta a infraestrutura.
NEG-34/NEG-37 deverão validar o valor final positivo após arredondamento monetário,
inclusive para 99,99%. NEG-40 usará o inicial do snapshot selecionado;
NEG-41 decidirá contrapropostas após rejeição. NEG-30 pode seguir o padrão de
contratos puros sem antecipar entrada, parcelamento ou cálculos neste card.
