# ADR-002: Arquitetura hexagonal

Status: aceito

Data: 2026-12-08

## Contexto

Regras de negócio precisam permanecer independentes de frameworks e detalhes de persistência.

## Decisão

Domain usa Python puro. Application declara portas e orquestra casos de uso. Infrastructure implementa portas e ORM. Interfaces expõe HTTP. Dependências apontam para dentro; a composição ocorre na borda.

## Consequências

Não criar classes ou camadas vazias. Modelos ORM pertencem à infraestrutura e não devem ser usados como entidades de domínio. Imports das camadas serão verificados por testes.
