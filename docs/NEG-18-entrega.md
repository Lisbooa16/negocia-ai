# Entrega NEG-18 — autenticação e permissões

Data: 2026-12-08. Branch: `feat/NEG-18`, criada sobre `develop` atualizado em
`c9a5c99` (merge do PR #8/NEG-17). Alterações locais, sem merge automático.

## Ajustes após code review do PR #9

Os dois apontamentos P2 e a sugestão P3 foram atendidos sobre o commit 92c448b:

- Autenticação: o adapter conserva a instância efetivamente autenticada pelo
  Django. Revalida User ativo e compara os session auth hashes em tempo constante
  antes de estabelecer a sessão. Uma troca de senha já confirmada rejeita o login
  com 403 genérico. login recebe a instância original e o backend verificado;
  uma troca posterior deixa a sessão vinculada ao hash antigo, invalidado pelo
  Django na requisição seguinte. Nenhum hash passa pelo port, JSON ou logs.
- Logout: o teste agora verifica separadamente a remoção da chave anterior na
  rotação e a existência/remoção da chave vigente imediatamente antes/depois do
  logout. A tentativa de reutilização usa essa chave vigente invalidada.
- Locks: autorização preliminar antes da transação impede requisições já não
  autorizadas de adquirir locks de tenants. A revalidação sob locks permanece
  obrigatória e a ordem Tenant → User → Membership → Creditor foi preservada.

A regressão de troca de senha foi executada antes da correção e falhou: o
código original retornou 200. Foram adicionados seis cenários: troca de senha
após autenticar, troca imediatamente antes de login e quatro negativas sem
SELECT FOR UPDATE (sem Membership, Membership inativa, tenant suspenso/ausente).
O teste existente de role insuficiente também verifica ausência de row locks.

Validação desta revisão: **380 testes aprovados, sem skips**, com PostgreSQL 17
e Redis 7.4 reais e exclusivos de testes, em 55,64 s; 167 unitários e 213 de
integração. Os 16 cenários de escrita/revogação e dois bootstraps concorrentes
continuam aprovados. Cobertura global reportada: **95%** (1.216 instruções, 50
não cobertas, 154 branches); tenancy permanece com **100%** de linhas e branches.
O percentual arredondado da entrega original era 96%; o novo relatório é
`coverage.xml`, gerado novamente e ignorado pelo Git.

Ruff, formatação, Mypy (101 arquivos), Django check, ausência de migrations
pendentes, OpenAPI sem warnings e pre-commit foram aprovados novamente.
README e ADR-007 foram atualizados. Não houve nova migration, dependência ou
alteração de CI. Docker Compose e GitHub Actions não foram reexecutados nesta
revisão; os resultados Docker abaixo pertencem à entrega original.

## Implementação

Autenticação oficial Django por sessão, persistida no PostgreSQL, com rotação
de chave, logout, CSRF explícito inclusive no login anônimo e cookies HttpOnly,
SameSite=Lax e Secure em produção. User, sua PK e migration inicial preservados.
Não há JWT, registro público, frontend ou alteração dos três jobs existentes.

Membership é entidade imutável UUID vinculando user_id inteiro e tenant_id UUID,
role MANAGER/OPERATOR, status ACTIVE/INACTIVE e timestamps UTC. Novos vínculos
são ativos. A migration aditiva 0002 adiciona FKs PROTECT, unicidade (tenant,user),
checks e índices compostos sem recriar User ou remover dados existentes.

Ports específicos de autenticação, rate limiting e Membership mantêm domínio e
aplicação livres de Django. ResolveAuthenticatedContext consulta o estado ativo
de User, Tenant e Membership no PostgreSQL, autoriza a ação e constrói o contexto
com actor_id autenticado pelo servidor. Não há tenant padrão, role do cliente,
cache de permissões ou bypass global. O resolver operacional anterior é preservado.

Credores ganham detalhe, paginação no banco e atualização atômica de dados/status.
Os contratos anteriores de CLI/listagem permanecem disponíveis. A entidade valida
o conjunto completo antes de escrever; campos imutáveis/desconhecidos são
rejeitados e alterações equivalentes preservam updated_at. Duplicidades mantêm
a classificação anterior de IntegrityError por SQLSTATE e constraint.

Foi acrescentado somente `djangorestframework-stubs` como dependência de
desenvolvimento, para analisar os novos adapters DRF sem reduzir o Mypy.
Dependências de runtime e requirements.txt permanecem iguais.

## RBAC e endpoints

| Permissão | Manager | Operator |
|---|---|---|
| creditor:list | Sim | Sim |
| creditor:read | Sim | Sim |
| creditor:create | Sim | Não |
| creditor:update | Sim | Não |
| membership:list | Sim | Não |
| membership:manage | Sim | Não |
| audit:read | Sim | Não |

As permissões de Membership/auditoria são declarações; seus endpoints pertencem
a NEG-19/NEG-20. Ações/papéis desconhecidos são negados. is_staff/is_superuser
nunca concedem acesso ao tenant sem Membership.

| Método | Endpoint | Sucesso |
|---|---|---|
| GET | /api/v1/auth/csrf/ | 200, token mascarado + cookie, sem cache |
| POST | /api/v1/auth/login/ | 200, username e authenticated |
| POST | /api/v1/auth/logout/ | 204 |
| GET | /api/v1/auth/me/ | 200, identidade própria e vínculos ativos |
| GET | /api/v1/tenants/{tenant_id}/creditors/ | 200, página scoped |
| POST | /api/v1/tenants/{tenant_id}/creditors/ | 201 |
| GET | /api/v1/tenants/{tenant_id}/creditors/{creditor_id}/ | 200 |
| PATCH | /api/v1/tenants/{tenant_id}/creditors/{creditor_id}/ | 200 |

Listagem: status opcional, offset >= 0 e limit entre 1 e 100 (padrão 20), ordem
external_reference/id, resposta count/offset/limit/results. Não há DELETE.

Erros usam code/detail: 400 validação, 403 credenciais/sessão/CSRF/autorização,
404 credor ausente/externo, 409 duplicidade, 429 cota com Retry-After e 503 Redis
indisponível no login. As respostas de acesso ao tenant não revelam se ele
existe, está suspenso ou não possui vínculo ativo. Credenciais incorretas,
usuário inexistente e usuário inativo têm a mesma resposta pública.

## Autenticação, bootstrap e exemplos

O [README](../README.md#autenticação-e-permissões-neg-18) inclui variáveis,
criação segura de User com getpass/validate_password e exemplos curl completos:
obter CSRF/cookie, autenticar, atualizar token após login, consultar me, selecionar
explicitamente um UUID autorizado, listar/criar credores e fazer logout.

Provisionamento inicial:

```sh
uv run python manage.py bootstrap_tenant_manager --tenant-slug assessoria-alfa --username manager.alfa --actor-ref operator-001
```

Exige User já existente/ativo e tenant ativo. Não recebe nem altera senhas.
Mesmo MANAGER ACTIVE é idempotente, sem evento duplicado. Outro Manager ativo,
Operator ou Membership inativa é rejeitado. Lock do tenant e constraint protegem
concorrência. actor_ref CLI permanece declarado; actor_id HTTP vem da sessão.

## Rate limiting, concorrência e auditoria

Redis compartilhado executa Lua para incrementar e expirar duas cotas
independentes: 5 por identificador normalizado e 30 por REMOTE_ADDR em 300 s,
configuráveis. Sucessos e tentativas limitadas também consomem cotas. A janela
não desliza; o último intervalo inferior a um segundo continua bloqueado.
Chaves são HMAC-SHA256 com segredo específico ou derivado de SECRET_KEY, sem
username/IP bruto. X-Forwarded-For é ignorado; não há configuração implícita de
proxies confiáveis. Sem Redis, login falha com 503, sem fallback LocMem.

Escritas HTTP envolvem autorização e caso de uso em uma transação. Locks seguem
Tenant → User → Membership → recurso. A autorização é considerada válida na
reconsulta sob locks, mantidos até commit/rollback. Revogação confirmada antes
desse ponto nega a operação; revogação posterior espera a escrita confirmar.
Suspensão continua compatível com os repositories anteriores. Leituras revalidam
no início, mas uma requisição já iniciada pode terminar durante revogação.

Eventos provisórios cobrem login aceito/rejeitado/limitado, logout, negativas por
Membership/role/escopo, bootstrap e criação/alteração de credor. Sucessos de
mutações usam on_commit; eventos de credores incluem o actor_id do contexto,
sem duplicar sucessos na view. Não são registrados credenciais, cookies, tokens,
IP/username de tentativa, corpos/headers completos ou erros de drivers.

## Matriz de segurança executada

| Área | Cenários verificados |
|---|---|
| Membership/RBAC puro | UUID/IDs, enums, datas, imutabilidade, matriz completa e deny-by-default |
| Sessão real | Login, rotação anônima e repetida, logout, reuso de sessão invalidada, expiração |
| CSRF | Cookie/token real; ausência/invalidez no login; logout e POST/PATCH sem token negados |
| Identidade | Falhas de credenciais equivalentes; usuário inativo; desativação após validar senha |
| Me | Somente identidade própria, roles por tenant, exclusão de vínculos/tenants inativos e lista vazia |
| Credores | Manager lê/escreve; Operator lê; sem vínculo/inativo/superuser sem vínculo são negados |
| Isolamento | A/B, credor externo/ausente com mesmo 404; sem consultas de negócio antes da autorização |
| Payload | Campos desconhecidos/imutáveis, tenant/role forjados, status inicial arbitrário e UUID malformado |
| Atualização | Campos múltiplos, normalização, idempotência, rollback e dados intactos após rejeição |
| Paginação | Limites, ordem, filtro e LIMIT/OFFSET observados no SQL |
| Revogação | Membership, role, User e Tenant alterados; próxima escrita negada, outro tenant preservado |
| Redis real | Cotas independentes, HMAC, TTL, último fragmento da janela, concorrência de 20 tentativas, 429/503 |
| Origem/logs | X-Forwarded-For não contorna cota; username/senha não aparecem nos eventos |
| Bootstrap | Idempotência, rejeições, rollback/eventos e disputa entre mesmo/diferentes usuários |
| PostgreSQL | Criação/atualização versus revogação de vínculo, role, User e Tenant, nas duas ordens |
| Migrations | Aplicação em banco vazio e evolução com User/Tenant/Creditor sintéticos preservados |
| Produção | Cookies, sessões, schema/Swagger restritos e configuração existente preservada |
| Arquitetura | Imports por camada e proibição de resolver operacional/leitor administrativo em HTTP |

Concorrência usa conexões independentes, barreiras/Event e pg_stat_activity para
observar bloqueio real. Não utiliza SQLite como evidência de locks.

## Resultados reais da entrega original (92c448b)

Ambiente: Windows, Python 3.11.1, PostgreSQL 17 e Redis 7.4. Serviços exclusivos
`neg18-test-postgres`/`neg18-test-redis`, portas locais 55418/56418, banco de teste
criado pelo pytest-django e Redis /15. Nenhum teste reutiliza URLs de produção
ou executa flushdb. Compose de desenvolvimento foi validado separadamente.

Foram adicionados **197 cenários parametrizados**, passando de 177 para **374**:
**167 unitários** (+85) e **207 de integração** (+112). Nenhum teste anterior
foi removido. A execução completa final teve **374 aprovados, sem skips**, em
53,99 s, usando PostgreSQL e Redis reais.

| Validação | Resultado |
|---|---|
| uv sync --locked | Aprovado; lock atualizado somente para stubs DRF |
| manage.py check | Sem problemas, no host e Compose |
| makemigrations --check --dry-run | Nenhuma alteração pendente |
| spectacular --validate --fail-on-warn | Aprovado, sem warnings |
| pytest tests/unit | 167 aprovados |
| pytest tests/integration | Aprovado com PostgreSQL/Redis reais |
| pytest --cov=src --cov-branch | 374 aprovados; cobertura global reportada 96% |
| ruff check . | Aprovado |
| ruff format --check . | Aprovado |
| mypy src | Aprovado, 101 arquivos |
| pre-commit run --all-files | Aprovado |
| pre-commit run --files (arquivos novos) | Aprovado, incluindo arquivos ainda não rastreados |
| docker compose up --build --wait | Build aprovado, serviços saudáveis |
| docker compose exec api python manage.py migrate (duas vezes) | Primeira aplica 0002; segunda sem pendências |
| Docker readiness | HTTP 200, status ready |

Cobertura combinada de linhas/branches reportada pelo coverage: **96%**;
1.205 instruções, 49 não cobertas, 152 branches. XML: 1.156/1.205 linhas (95,93%)
e 141/152 saídas de branches (92,76%). Identity: 405/405 linhas e 59/60 branches;
Tenancy: **658/658 linhas e 74/74 branches, 100%**. Settings de produção verificados
em subprocessos não entram na medição do processo principal. coverage.xml foi
gerado e permanece ignorado pelo Git. Schema e JUnit foram gerados no diretório
temporário, sem credenciais reais.

## Limitações e continuidade

O [ADR-007](adr/ADR-007-session-authentication-and-tenant-rbac.md) detalha decisões,
alternativas (incluindo JWT), ponto de autorização e riscos. Sessões exigem banco;
Redis indisponível impede novos logins. Cotas por conta permitem indisponibilidade
temporária por abuso; proxies compartilham REMOTE_ADDR. Não há CORS configurado
para frontend de outra origem. Leituras iniciadas não são revogadas retroativamente.
Sem RLS, ORM/SQL privilegiado pode ignorar ports e imutabilidade de entidades.

NEG-19 deve reutilizar ordem de locks e revalidação ao gerenciar Memberships.
NEG-20 poderá persistir eventos nos pontos de emissão existentes, preservando
on_commit e a distinção actor_id autenticado/actor_ref declarado. Não há tabela
AuditEvent, CRUD público de Membership, convites, recuperação de senha ou funções
financeiras nesta entrega. Jobs remotos de GitHub Actions não foram executados
nesta sessão; a configuração dos três jobs foi preservada e os checks locais
correspondentes foram executados. Nenhum merge foi realizado.

## Arquivos criados e modificados

O inventário abaixo inclui arquivos de pacote `__init__.py` necessários aos novos
módulos. Nenhuma migration inicial foi alterada.

### Modificados

- `.env.example`
- `README.md`
- `pyproject.toml`
- `src/config/settings/base.py`
- `src/config/settings/local.py`
- `src/config/settings/production.py`
- `src/config/settings/test.py`
- `src/config/urls.py`
- `src/modules/identity/infrastructure/django/models.py`
- `src/modules/tenancy/application/ports/creditor_repository.py`
- `src/modules/tenancy/domain/entities.py`
- `src/modules/tenancy/infrastructure/audit.py`
- `src/modules/tenancy/infrastructure/repositories/django_creditor_repository.py`
- `tests/integration/test_production.py`
- `tests/unit/test_architecture.py`
- `uv.lock`

### Criados

- `docs/NEG-18-entrega.md`
- `docs/adr/ADR-007-session-authentication-and-tenant-rbac.md`
- `src/config/settings/authentication.py`
- `src/modules/identity/application/__init__.py`
- `src/modules/identity/application/ports/__init__.py`
- `src/modules/identity/application/ports/authentication.py`
- `src/modules/identity/application/ports/login_rate_limiter.py`
- `src/modules/identity/application/ports/membership_repository.py`
- `src/modules/identity/application/use_cases/__init__.py`
- `src/modules/identity/application/use_cases/authenticate_user.py`
- `src/modules/identity/application/use_cases/bootstrap_manager.py`
- `src/modules/identity/application/use_cases/resolve_authenticated_context.py`
- `src/modules/identity/domain/__init__.py`
- `src/modules/identity/domain/entities.py`
- `src/modules/identity/domain/enums.py`
- `src/modules/identity/domain/exceptions.py`
- `src/modules/identity/domain/permissions.py`
- `src/modules/identity/infrastructure/authentication/__init__.py`
- `src/modules/identity/infrastructure/authentication/django_authentication.py`
- `src/modules/identity/infrastructure/django/management/__init__.py`
- `src/modules/identity/infrastructure/django/management/commands/__init__.py`
- `src/modules/identity/infrastructure/django/management/commands/bootstrap_tenant_manager.py`
- `src/modules/identity/infrastructure/django/migrations/0002_membership.py`
- `src/modules/identity/infrastructure/repositories/__init__.py`
- `src/modules/identity/infrastructure/repositories/memberships.py`
- `src/modules/identity/infrastructure/security/__init__.py`
- `src/modules/identity/infrastructure/security/audit.py`
- `src/modules/identity/infrastructure/security/authorized_operation.py`
- `src/modules/identity/infrastructure/security/login_rate_limiter.py`
- `src/modules/identity/interfaces/__init__.py`
- `src/modules/identity/interfaces/api/__init__.py`
- `src/modules/identity/interfaces/api/errors.py`
- `src/modules/identity/interfaces/api/serializers.py`
- `src/modules/identity/interfaces/api/urls.py`
- `src/modules/identity/interfaces/api/views.py`
- `src/modules/tenancy/application/use_cases/get_creditor.py`
- `src/modules/tenancy/application/use_cases/list_creditors_page.py`
- `src/modules/tenancy/application/use_cases/update_creditor.py`
- `src/modules/tenancy/interfaces/__init__.py`
- `src/modules/tenancy/interfaces/api/__init__.py`
- `src/modules/tenancy/interfaces/api/serializers.py`
- `src/modules/tenancy/interfaces/api/urls.py`
- `src/modules/tenancy/interfaces/api/views.py`
- `tests/integration/identity/__init__.py`
- `tests/integration/identity/conftest.py`
- `tests/integration/identity/test_auth_api.py`
- `tests/integration/identity/test_authorization.py`
- `tests/integration/identity/test_bootstrap.py`
- `tests/integration/identity/test_concurrency.py`
- `tests/integration/identity/test_migrations.py`
- `tests/integration/identity/test_rate_limiter.py`
- `tests/integration/tenancy/test_update_and_page.py`
- `tests/unit/identity/test_identity.py`
- `tests/unit/tenancy/test_update_creditor.py`
