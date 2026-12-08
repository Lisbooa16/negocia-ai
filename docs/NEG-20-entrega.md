# Entrega NEG-20 ? auditoria de acessos

Data: 2026-12-08. Branch: `feat/NEG-20`, criada de `origin/develop` atualizado
no baseline `36bf6cdcd4c458e3d917e75980406e4028bf86c0`. Sem merge autom?tico.

## Corre??es do review do PR #10

Revis?o aplicada sobre `7b828b5`, em 2026-12-08.

- P2 ? contexto em rejei??es: as views de credores conservam na requisi??o o
  TenantContext retornado por authorized_operation, somente ap?s a autoriza??o
  concluir e, nas escritas, ap?s revalida??o sob locks. O handler confere o ator
  autenticado e usa esse contexto para falhas de neg?cio, escopo e persist?ncia
  ap?s o rollback. N?o infere autoriza??o da URL, body ou headers. A grava??o
  preserva o tenant explicitamente validado e continua descartando o alvo das
  tentativas rejeitadas. Login e acesso sem Membership continuam globais.
- P2 ? cache: AuditListView aplica never_cache ao dispatch. Sucessos e erros
  tratados possuem no-store/no-cache/private/must-revalidate/max-age=0 e Expires.
- Nove regress?es novas verificam conflito com persist?ncia ap?s rollback,
  visibilidade da rejei??o somente para o tenant correto, equival?ncia de recurso
  inexistente/externo em GET/PATCH, aus?ncia de alvo externo, independ?ncia entre
  requisi??es e headers de cache para 200/400/403/405/503.
- P3 opcional: origem dos adapters continua INTERNAL, conforme decis?o original;
  esta revis?o se concentra nos dois P2 solicitados. N?o houve altera??o de schema,
  migrations, permiss?es, locks ou configura??o de CI.

Valida??o desta revis?o: **501 testes aprovados, sem skips**, com PostgreSQL 17
e Redis 7.4 reais e exclusivos de teste, em 72,46 s; cobertura global **96%**
(1.651 statements, 54 n?o cobertos, 244 branches e oito parcialmente cobertos).
Os nove cen?rios novos passaram tamb?m em execu??o direcionada. A primeira
inicializa??o dos testes ocorreu antes de o PostgreSQL estar pronto; ap?s
pg_isready confirmar disponibilidade, as execu??es direcionada e completa
passaram. Django check, aus?ncia de migrations pendentes, OpenAPI sem warnings,
Ruff, formata??o, Mypy (133 arquivos) e pre-commit passaram. O novo arquivo de
testes tamb?m foi verificado explicitamente pelo pre-commit. Docker Compose e
CI remoto n?o foram reexecutados nesta revis?o; os resultados abaixo pertencem
? implementa??o original. Nenhum commit, push ou merge foi realizado nesta revis?o.

## Implementa??o e arquivos

- `src/modules/audit/domain/`: AuditEvent frozen/slots, enums, valida??o de invariantes e AuditMetadata imut?vel por allowlist.
- `src/modules/audit/application/`: ports separados de append/leitura, RecordAuditEvent, ListAuditEvents e filtros/pagina??o/resultados tipados.
- `src/modules/audit/infrastructure/`: writer/reader Django, correla??o com restaura??o de contexto, middleware HTTP, app/model e duas migrations novas com strings congeladas.
- `src/modules/audit/interfaces/api/`: consulta Manager por tenant, serializers estritos, pagina??o SQL e OpenAPI.
- Identity: adapter de auditoria unificado, login com sess?o/evento transacionais, logout seguro, tratamento de falhas/nega??es/CSRF e bootstrap correlacionado.
- Tenancy: adapter unificado, sucessos na transa??o existente, idempot?ncia de status, remo??o da dupla emiss?o de conflitos e comandos correlacionados.
- Config: app/middleware/rota registrados; contratos de erro de muta??es incluem 503.
- `tests/unit/audit/`, `tests/integration/audit/` e novos exemplos nos testes arquiteturais. O teste anterior de isolamento de actor_ref passou a usar uma a??o v?lida do cat?logo, preservando o cen?rio.
- README e ADR-008 documentam consulta, opera??o, decis?es e limites. Migrations anteriores e os tr?s jobs de CI n?o foram alterados.

## Modelo, cat?logo e seguran?a

A tabela `audit_auditevent` mant?m UUID id/correlation_id, occurred_at UTC,
actor_id inteiro opcional, actor_ref t?cnica opcional, actor_verified, tenant_id
UUID opcional, action/outcome, target_type/target_id, reason_code e JSON metadata.
Os identificadores s?o snapshots escalares: nenhuma exclus?o em cascata de
User/Tenant pode eliminar o hist?rico. N?o h? updated_at ou API de muta??o.
Constraints validam combina??es de cat?logo, identidade, alvo e autentica??o
global, incluindo os casos NULL. ?ndices atendem tenant/data/id, a??o/data e correla??o.

A??es: auth.login, auth.logout, access.denied, tenant.create,
tenant.change_status, creditor.create, creditor.update, creditor.change_status,
membership.bootstrap, membership.change_role, membership.change_status.
Resultados: SUCCESS, DENIED, FAILURE. Motivos e suas combina??es est?o no
[ADR-008](adr/ADR-008-persistent-security-and-administrative-audit-trail.md).

Sucessos administrativos s?o inseridos ap?s a mudan?a e antes do commit,
preservando Tenant ? User ? Membership ? recurso. Falha obrigat?ria impede a
mudan?a. Rollback externo tamb?m elimina o evento. No-op n?o produz evento de
altera??o. Repositories n?o duplicam conflitos que o comando/handler HTTP j?
registra ap?s rollback. Nega??es sem contexto comprovado s?o globais e nunca
conservam o identificador de um recurso externo. Falha ao registrar nega??o n?o
transforma a resposta original em autoriza??o ou indisponibilidade.

Login salva explicitamente sess?o e evento na mesma transa??o, preservando o
snapshot de credenciais do NEG-18. Apenas ap?s commit a resposta publica o
cookie; SessionMiddleware n?o faz uma segunda grava??o. Falha de auditoria
remove o estado autenticado em mem?ria e a chave anterior e retorna 503.
Logout invalida a sess?o primeiro e preserva essa invalida??o mesmo sem auditoria.

Metadata aceita somente source=HTTP/CLI/INTERNAL (default INTERNAL nos adapters
existentes). Tipos, valores livres, campos desconhecidos e estruturas aninhadas
s?o rejeitados. A API omite metadata e actor_ref. O correlation_id ? UUID novo
por requisi??o/comando; header do cliente ? ignorado e o token ? restaurado em finally.

## Endpoint e uso

`GET /api/v1/tenants/{tenant_id}/audit-events/`, permiss?o `audit:read`, exige
Manager com Membership ativa e tenant ativo; superuser n?o substitui Membership.
Filtros: action, outcome, occurred_from e occurred_to inclusivos com timezone.
limit 1?100 (20 por padr?o), offset >= 0 (0 por padr?o); ordena??o
occurred_at DESC, id DESC. Campos desconhecidos e intervalos invertidos: 400.
Nega??es: 403. Indisponibilidade: 503. M?todos de muta??o autorizados: 405.
Resposta: count, limit, offset, results; header X-Correlation-ID tamb?m em erros.

```bash
curl --cookie cookies.txt   'http://localhost:8000/api/v1/tenants/00000000-0000-0000-0000-000000000001/audit-events/?action=creditor.create&outcome=SUCCESS&limit=20&offset=0'
```

## Matriz de testes

| Garantia | Evid?ncia |
| --- | --- |
| Entidade/enums/identidade/UTC imut?veis | unit/audit/test_domain.py |
| Allowlist, CPF/senha/token/cookie/campos livres rejeitados | unit/audit/test_domain.py |
| Ports/contexto/pagina??o inv?lidos | unit/audit/test_domain.py |
| Contexto restaurado e threads independentes | unit/audit/test_correlation.py |
| Constraints reais, inclusive combina??es NULL | integration/audit/test_persistence.py |
| Falha obrigat?ria reverte tenant, credor e bootstrap | integration/audit/test_persistence.py |
| Rollback externo e idempot?ncia | integration/audit/test_persistence.py |
| Conex?es PostgreSQL independentes, correla??o/tenant e rollback concorrentes | integration/audit/test_persistence.py |
| Manager A/B, Operator, aus?ncia de v?nculo e superuser | integration/audit/test_api.py |
| Membership revogada/inativa e tenant suspenso | integration/audit/test_api.py |
| Eventos globais/externos isolados; dados internos omitidos | integration/audit/test_api.py |
| Filtros, datas, ordena??o determin?stica, limites, m?todos proibidos | integration/audit/test_api.py e test_persistence.py |
| Login sem sess?o utiliz?vel durante falha; replay da chave anterior rejeitado | integration/audit/test_api.py |
| Logout e nega??o preservados durante falha | integration/audit/test_api.py |
| CSRF, credenciais, cookie e correla??o de erros | integration/audit/test_api.py |
| Consulta indispon?vel retorna 503 sem detalhes de banco | integration/audit/test_api.py |
| Comandos com correla??o e rejei??o ap?s rollback | integration/audit/test_commands.py |
| Migration em baseline populado e reaplica??o idempotente | integration/audit/test_migrations.py |
| Rate limiting/Redis, troca de senha e revoga??o sob locks anteriores | suites identity/tenancy preservadas |
| Dire??o de depend?ncias positiva/negativa | unit/test_architecture.py |

## Valida??es reais

Resultado final: **492 testes aprovados, sem skips**, sendo **228 unit?rios** e
**264 de integra??o**, em 65,19 s na execu??o completa com cobertura. Foram
adicionados **111 cen?rios NEG-20**: 107 nos diret?rios audit e quatro exemplos
arquiteturais. A ?rvore tamb?m cont?m um teste local adicional de Swagger/CSRF
em `tests/integration/test_bootstrap.py`, preservado e n?o inclu?do no staging
desta tarefa. Isso explica o total em rela??o ao baseline informado de 380.

Cobertura global: **96%**, 1.640 statements, 54 n?o cobertos, 244 branches e
8 branches parcialmente cobertos. Entidade, cat?logo, queries e adapters de
persist?ncia de audit t?m 100% no relat?rio; metadata tem 94%. Relat?rio
`coverage.xml` regenerado, ignorado pelo Git conforme a configura??o existente.

| Comando | Resultado real |
| --- | --- |
| `uv sync --locked` | Passou; lock preservado |
| `uv run python manage.py check` | Sem problemas |
| `uv run python manage.py makemigrations --check --dry-run` | Sem altera??es pendentes |
| `uv run python manage.py spectacular --validate --fail-on-warn` | Passou, sem warnings (arquivo direcionado a TEMP) |
| `uv run pytest tests/unit` | Passou; execu??o separada de 224 e execu??o completa final de 228 ap?s adicionar quatro casos arquiteturais |
| `uv run pytest tests/integration` | Passou; execu??o separada de 261 e execu??o completa final de 264 ap?s adicionar tr?s regress?es |
| `uv run pytest --cov=src --cov-branch` | 492 passed; 96% |
| `uv run ruff check .` | Passou |
| `uv run ruff format --check .` | Passou |
| `uv run mypy src` | Passou, 133 arquivos |
| `uv run pre-commit run --all-files` | Todos os oito hooks passaram |
| Compose `up --build --wait` | Build e tr?s servi?os saud?veis |
| Compose `exec api python manage.py migrate` (duas vezes) | Primeira aplicou; segunda sem pend?ncias |
| Compose `exec api python manage.py check` | Sem problemas |

As primeiras execu??es identificaram problemas no tratamento da conex?o
indispon?vel, a??o sint?tica fora do cat?logo e organiza??o/coleta dos novos
testes. Esses problemas foram corrigidos; os n?meros acima s?o das valida??es
aprovadas, sem suprimir testes anteriores.

Os servi?os de teste s?o PostgreSQL 17 e Redis 7.4 dedicados, publicados apenas
em localhost:55432 e localhost:56379 (Redis DB 15). Nenhum teste de integra??o
ou concorr?ncia desta entrega usa SQLite como evid?ncia. Os testes unit?rios
bloqueiam rede e executam sem depender desses servi?os.

Compose validado no projeto isolado `negocia-neg20-validation`, com API_PORT=58020,
banco de teste pr?prio e sem alterar os servi?os/dados do Compose de desenvolvimento.
Build/healthcheck passaram; primeira migration aplicou as 20 migrations em banco
vazio, segunda retornou ?No migrations to apply?, e check passou. O teste de
migration tamb?m confirmou preserva??o de tenants, credores, usu?rios,
Memberships e sess?o sint?ticos j? existentes. N?o foi feito push, merge ou
execu??o remota do GitHub Actions; os tr?s jobs foram preservados.

## Limita??es e integra??o NEG-19

Append-only aplica-se aos ports e fluxos normais, sem WORM, RLS ou prote??o
contra DBA. Grants SELECT/INSERT para role runtime e credenciais separadas de
migration s?o recomenda??es operacionais, n?o mudan?as autom?ticas de roles.
N?o h? garantia de persistir nega??es/logout enquanto PostgreSQL estiver
indispon?vel: o comportamento original ? preservado e h? alerta sanitizado.
O boundary de falhas deve ficar fora da transa??o revertida; uma transa??o
externa futura envolvendo esse boundary exige revis?o. Login depende do backend
de sess?o DB e da aus?ncia de middleware posterior alterando a sess?o autenticada.
P?ginas offset podem mudar com inser??es concorrentes, sem snapshot entre p?ginas.

Sem importa??o hist?rica de logs, purge autom?tico, reten??o legal presumida,
exporta??o, frontend ou servi?os adicionais. Reten??o/descarte/backups e holds
de investiga??o precisam de pol?tica aprovada; n?o se alega conformidade integral
com LGPD. Crescimento por tr?fego hostil requer monitoramento de volume/erros,
lat?ncia de escrita e tamanho da tabela, com controles upstream e reten??o revisada.

NEG-19 deve usar o writer/RecordAuditEvent para a??es de role/status dentro da
mesma transa??o e ordem de locks. Convites/aceite/revoga??o precisam de cat?logo,
valida??o e migration pr?prios; nenhuma dessas funcionalidades foi implementada.
