# ADR-002: Arquitetura hexagonal

Status: aceito

Data: 2026-12-08

## Contexto

Regras de neg?cio precisam permanecer independentes de frameworks e detalhes de persist?ncia.

## Decis?o

Domain usa Python puro. Application declara portas e orquestra casos de uso. Infrastructure implementa portas e ORM. Interfaces exp?e HTTP. Depend?ncias apontam para dentro; a composi??o ocorre na borda.

## Consequ?ncias

N?o criar classes ou camadas vazias. Modelos ORM pertencem ? infraestrutura e n?o devem ser usados como entidades de dom?nio. Imports das camadas ser?o verificados por testes.
