# ADR-003: Persist?ncia

Status: aceito

Data: 2026-12-08

## Contexto

Precisamos de armazenamento relacional e de uma identidade extens?vel antes das primeiras migra??es.

## Decis?o

Adotar PostgreSQL em produ??o via Django ORM e psycopg. SQLite serve somente ao bootstrap local e testes atuais. User customizado m?nimo em identity ? criado em 0001_initial. Persistir instantes em UTC com USE_TZ; converter datas comerciais para America/Sao_Paulo explicitamente.

## Consequ?ncias

Segredos e URL do banco v?m do ambiente. Migra??es fazem parte do reposit?rio. Conex?o, comportamento e integra??o completa PostgreSQL ser?o validados em NEG-13; SQLite n?o demonstra essa compatibilidade.
