# ADR-003: Persistência

Status: aceito

Data: 2026-12-08

## Contexto

Precisamos de armazenamento relacional e de uma identidade extensível antes das primeiras migrações.

## Decisão

Adotar PostgreSQL em produção via Django ORM e psycopg. SQLite serve somente ao bootstrap local e testes atuais. User customizado mínimo em identity é criado em 0001_initial. Persistir instantes em UTC com USE_TZ; converter datas comerciais para America/Sao_Paulo explicitamente.

## Consequências

Segredos e URL do banco vêm do ambiente. Migrações fazem parte do repositório. Conexão, comportamento e integração completa PostgreSQL serão validados em NEG-13; SQLite não demonstra essa compatibilidade.
