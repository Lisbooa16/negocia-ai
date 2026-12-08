# ADR-001: Mon?lito modular

Status: aceito

Data: 2026-12-08

## Contexto

Precisamos iniciar o produto preservando limites entre contextos, sem distribuir prematuramente a opera??o.

## Decis?o

Manter uma aplica??o e uma unidade de implanta??o, com contextos sob src/modules. Criar somente m?dulos com comportamento. Identity come?a apenas com o modelo de persist?ncia User.

## Consequ?ncias

Reduz a complexidade operacional; exige disciplina nos contratos entre m?dulos. Extra??o de servi?os depender? de necessidade demonstrada.
