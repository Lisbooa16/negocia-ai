# ADR-001: Monólito modular

Status: aceito

Data: 2026-12-08

## Contexto

Precisamos iniciar o produto preservando limites entre contextos, sem distribuir prematuramente a operação.

## Decisão

Manter uma aplicação e uma unidade de implantação, com contextos sob src/modules. Criar somente módulos com comportamento. Identity começa apenas com o modelo de persistência User.

## Consequências

Reduz a complexidade operacional; exige disciplina nos contratos entre módulos. Extração de serviços dependerá de necessidade demonstrada.
