# Entrega NEG-17 — isolamento por tenant

Data: 2026-12-08. Branch: `feat/NEG-17`, criada sobre `develop` atualizado no
commit `5be94f5` (merge do PR #7/NEG-16). Alterações locais, sem merge automático.

## Implementação e decisões

- TenantContext imutável, tipado, sem dependência HTTP/ORM; exige UUID e aceita
  actor_id inteiro positivo ou None. Não representa prova de autorização.
- Resolução operacional interna valida formato antes do banco, existência e
  status ACTIVE; não inventa autenticação, ator verificado ou Membership.
- Todos os métodos de CreditorRepository e os três casos de uso normais exigem
  contexto explícito. Leituras normais também rejeitam tenants suspensos.
- Helper interno centraliza escopo ORM. Os ports não retornam QuerySets.
- Criação deriva tenant do contexto e rejeita entidade divergente antes de SQL.
  Alteração de status não permite transferência de tenant.
- Credor externo e inexistente retornam o mesmo CreditorNotFoundError.
- Leitura administrativa de suspensos preservada por port/caso de uso separados,
  somente de leitura, usados pelo comando existente list_creditors.
- Atomic, locks do tenant, revalidação sob lock, constraints, classificação de
  IntegrityError e auditoria após commit foram preservados. Nenhuma migration,
  dependência ou entidade financeira foi adicionada.

Detalhes e riscos no [ADR-006](adr/ADR-006-contexto-explicito-de-tenant.md).
O [README](../README.md) contém composição completa e exemplos de CLI.

## Contratos e propagação

As assinaturas são `create(context, creditor)`, `get_by_id(context, creditor_id)`,
`get_by_external_reference(context, reference)`, `list_by_tenant(context, status)`
e `update_status(context, creditor_id, status)`. Não há default para contexto.
TenantRepository continua como port de administração da organização raiz.

Na composição interna, com tenants/creditors já instanciados:

```python
context = ResolveOperationalContext(tenants).execute(tenant_id)
creditor = CreateCreditor(tenants, creditors).execute(context, "bank", "Banco")
result = creditors.get_by_id(context, creditor.id)
rows = ListCreditors(tenants, creditors).execute(context)
```

O mesmo objeto é propagado até o port, inclusive actor_id quando emitido por
uma futura fronteira confiável. O resolver operacional atual sempre usa None.

## Matriz de isolamento executada

| Cenário | Resultado observado |
|---|---|
| A/B listam seus credores | Apenas seus dois registros, ordem e filtros preservados |
| A consulta A1 | Sucesso |
| A consulta B1 ou UUID inexistente | Mesmo CreditorNotFoundError e mensagem |
| A altera B1 no repository ou caso de uso | Rejeição; snapshot do banco intacto |
| A cria entidade de B | TenantScopeViolationError, zero consultas; banco intacto |
| Contexto None | TenantContextRequiredError antes de SQL |
| UUID cru/string/objeto sem contexto | InvalidTenantContextError antes de SQL |
| UUID inválido no resolver | Rejeição antes de consulta de tenant |
| Tenant inexistente | TenantNotFoundError, sem consulta de credores |
| Tenant suspenso | Fluxos normais bloqueados; leitura administrativa preservada |
| Referência igual em A/B | Cada contexto recupera seu próprio recurso |
| Referência existente somente em B | A recebe CreditorNotFoundError |
| Escrita válida | tenant_id original preservado |
| A/B alternados e simultâneos | Sem contexto residual ou vazamento |
| Suspensão concorrente com criação/alteração | Serialização por lock, revalidação e estado final correto |
| Duplicidades concorrentes | Uma criação e um erro de duplicidade |
| CLI, rollback e eventos | Comandos preservados; sucesso somente após commit |
| Imports arquiteturais | Cenários permitidos/rejeitados e fontes reais verificados |

Foram adicionados **95 cenários parametrizados**: 38 de contexto/casos de uso,
41 de isolamento em integração, 13 de arquitetura e 3 concorrentes.
Os testes anteriores foram adaptados, sem remoção de cenários.

## Validação real

Ambiente: Windows, Python 3.11.1, PostgreSQL 17 e Redis 7.4. Integração e cobertura
usaram containers exclusivos de teste, banco criado pelo pytest-django e Redis
no índice /15, separados dos serviços Compose de desenvolvimento.

| Comando | Resultado |
|---|---|
| `uv sync --locked` | Aprovado, lockfile preservado |
| `uv run python manage.py check` | Sem problemas |
| `uv run python manage.py makemigrations --check --dry-run` | Nenhuma alteração |
| `uv run pytest tests/unit` | 82 aprovados, sem rede/banco/Redis |
| `uv run pytest tests/integration` | 95 aprovados com PostgreSQL/Redis reais |
| `uv run pytest --cov=src --cov-branch --cov-report=term-missing --cov-report=xml` | 177 aprovados, sem skips, execução final em 54,69 s |
| `uv run ruff check .` | Aprovado |
| `uv run ruff format --check .` | Aprovado, inclusive blocos Python do README |
| `uv run mypy src` | Aprovado, 60 arquivos |
| `uv run pre-commit run --all-files` | Aprovado |
| `uv run pre-commit run --files <arquivos novos>` | Aprovado; novos arquivos também verificados |
| `uv run python manage.py spectacular --validate --fail-on-warn` | Aprovado |
| `docker compose up --build --wait` | Build concluído, serviços saudáveis |
| `docker compose exec api python manage.py migrate` (duas vezes) | Ambas aprovadas, nenhuma migration pendente |
| `docker compose exec api python manage.py check` | Sem problemas |
| Readiness, UID e dependências no Compose | HTTP 200 ready, UID 10001, PostgreSQL conectado e escrita/leitura/remoção de chave Redis aprovadas |

Cobertura global de linhas e branches: **93%**; 646 instruções, 45 não cobertas e
82 branches, com 3 parcialmente cobertos. Todos os arquivos do módulo tenancy
atingiram **100%**, incluindo branches. `coverage.xml` foi gerado e permanece
ignorado pelo Git. As lacunas globais são de configuração/entrypoints, incluindo
settings de produção exercitados por subprocessos fora dessa medição.

Os workflows existentes continuam configurados, com PostgreSQL/Redis reais no
Backend Validation. As execuções remotas dos três jobs GitHub Actions não foram
disparadas nesta entrega local; sua aprovação remota permanece pendente.
A revisão automática bloqueou a simulação de indisponibilidade por
`docker compose stop`, informando somente “blocked by policy”. Nenhum serviço
foi interrompido por essa tentativa e essa etapa adicional do Docker Smoke Test
não foi executada. Os demais checks Docker acima foram efetivamente executados.

## Arquivos criados

```text
docs/NEG-17-entrega.md
docs/adr/ADR-006-contexto-explicito-de-tenant.md
src/modules/tenancy/application/tenant_context.py
src/modules/tenancy/application/resolve_operational_context.py
src/modules/tenancy/application/ports/administrative_creditor_reader.py
src/modules/tenancy/application/use_cases/list_creditors_for_administration.py
src/modules/tenancy/infrastructure/repositories/tenant_scope.py
src/modules/tenancy/infrastructure/repositories/django_administrative_creditor_reader.py
tests/unit/tenancy/test_tenant_context.py
tests/integration/tenancy/test_tenant_isolation.py
```

## Arquivos modificados

```text
README.md
docs/adr/ADR-005-shared-database-multi-tenancy.md
src/modules/tenancy/application/ports/creditor_repository.py
src/modules/tenancy/application/use_cases/create_creditor.py
src/modules/tenancy/application/use_cases/list_creditors.py
src/modules/tenancy/application/use_cases/change_creditor_status.py
src/modules/tenancy/domain/exceptions.py
src/modules/tenancy/infrastructure/django/management/base.py
src/modules/tenancy/infrastructure/django/management/commands/list_creditors.py
src/modules/tenancy/infrastructure/repositories/django_creditor_repository.py
tests/unit/tenancy/test_use_cases.py
tests/unit/test_architecture.py
tests/integration/tenancy/test_persistence.py
tests/integration/tenancy/test_concurrency.py
```

## Limites e integração NEG-18

ORM/SQL privilegiados continuam capazes de contornar os ports; não há RLS.
Testes estáticos de imports não comprovam segurança absoluta. Leituras verificam
status no início da operação, sem lock contra uma suspensão concorrente.

NEG-18 deverá autenticar, verificar tenant, Membership ativa, papel e autorização
da ação antes de construir TenantContext com user.pk. A URL é seletor; headers,
actor_id, is_staff e is_superuser não autorizam automaticamente. HTTP deverá
retornar 403 sem revelar tenants não autorizados e, após autorizar o contexto,
404 idêntico para recurso inexistente ou externo. Não há endpoints de negócio ou
resolver autenticado nesta entrega. Futuros relacionamentos exigem o mesmo
escopo e avaliação de integridade composta no banco; workers devem revalidar
tenant explicitamente, e cache seguirá o padrão documentado no ADR-006.
