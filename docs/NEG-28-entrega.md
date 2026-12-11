# NEG-28 ? Versionamento de pol?ticas

Base: develop ap?s merge do PR #18, commit 011dc6e. Branch: feat/NEG-28.
Entrega solicitada: commit e push, sem abrir PR e sem merge do NEG-28.
Requisitos conferidos com o refinamento do Jira NEG-28 e o anexo fornecido.
O CI definitivo do NEG-27 (7b5f70a) passou: execu??o 48685300414.

## Implementa??o e decis?es

- Cinco opera??es administrativas para criar/listar/detalhar vers?es, publicar
  e alterar enabled. Contratos estritos, snapshot completo, pagina??o SQL,
  allowlist e oculta??o de created_by. OpenAPI inclui sess?o, CSRF, erros e replay.
- Comandos/resultados imut?veis, PolicyRepository tipado e cinco casos de uso;
  dom?nio Python puro. Reutiliza??o de PolicyTerms e SelectionCriteria existentes.
- Numera??o exclusiva pelo servidor, compara??o otimista sob lock, limite de
  inteiro persist?vel, sem retry autom?tico e sem sobrescrever vers?es antigas.
- Transi??o ?nica DRAFT ? PUBLISHED, rel?gio UTC injet?vel capturado sob lock,
  in?cio imediato ou futuro, proibi??o de retroatividade e ordem estritamente
  crescente. S? ?ltimo DRAFT; replay autorizado de qualquer publica??o hist?rica.
- Resolu??o pura e consulta interna SQL limitada para uma policy, intervalos
  semiabertos, sem antecipa??o de agendamento nem ressurgimento ap?s expira??o.
  latest_version continua sendo ?ltima revis?o cadastrada. enabled representa o
  estado atual, sem reconstruir habilita??o em datas passadas.
- No-op de status/replay preserva timestamps e n?o duplica SUCCESS. Reativa??o
  exige pais ativos, preserva vig?ncia e n?o publica rascunhos.
- RBAC Manager/Operator e callers diretos revalidados; consumidor e superuser sem
  Membership n?o t?m bypass. CSRF real, cache privado/no-store e correlation ID.
- Tenant ? User ? Membership ? Creditor ? Portfolio ? Policy ? Version, serializa??o
  existente por tenant, sem chamadas de rede na transa??o. Tenants diferentes
  seguem independentes. Verifica??es de metadados hist?ricos permanecem no SQL.
- Auditoria obrigat?ria transacional: policy.version.create/publish com alvo
  POLICY_VERSION, policy.status.change com POLICY. Sem termos, valores, nome ou
  payload. Falhas/nega??es auditadas ap?s rollback e sem alvos n?o autorizados.
- P3 do NEG-27 corrigido: hidrata??o incompat?vel gera 503
  policy_state_unavailable sanitizado, incluindo leituras antigas.

## Endpoints

Prefixo `/api/v1/tenants/{tenant_id}/policies/{policy_id}/`:

| M?todo | Sufixo | Permiss?o |
| --- | --- | --- |
| POST | versions/ | policy:version:create ? Manager |
| GET | versions/ | policy:version:read ? Manager/Operator |
| GET | versions/{version_id}/ | policy:version:read ? Manager/Operator |
| POST | versions/{version_id}/publish/ | policy:version:publish ? Manager |
| PATCH | status/ | policy:manage ? Manager |

## Persist?ncia e migrations

Policy 0003 refor?a pv_publication_state com effective_from >= published_at,
preserva CHECKs e FKs compostas, adiciona pv_published_start_unique condicional. O pr?prio ?ndice ?nico parcial
(policy, effective_from) atende a consulta temporal descendente por varredura
reversa; n?o foi adicionado outro ?ndice redundante. Audit 0013
amplia cat?logos de a??es, alvos e resultados, com depend?ncia expl?cita.
Nenhuma migration hist?rica foi alterada e nenhum dado incompat?vel ? reparado.
Upgrade populado NEG-27 e reverse/reapply usam bancos descart?veis; a su?te
existente tamb?m verifica preserva??o de dados financeiros, sess?es, imports e
hist?rico anterior. Reverse do cat?logo pode falhar se novos eventos existirem:
n?o apagar auditoria para possibilitar rollback; preferir corre??o adiante.

## Testes e valida??es

Novos testes cobrem dom?nio/vig?ncia, casos de uso, payloads estritos, RBAC/CSRF,
IDOR, consumidor real, replay por outro Manager/revoga??o, constraints com SQLSTATE
e nome, pagina??o SQL, corrup??o persistida, rollback de vers?es/root/auditoria/
transa??o externa, concorr?ncia com conex?es independentes e evid?ncia de locks.
Corridas incluem revis?o/revis?o, publish/publish, publish/revis?o, desabilita??o,
suspens?o, revoga??o/rebaixamento, usu?rio inativo e pais inativos, reativa??o e
opera??es em tenants distintos.

Valida??es confirmadas antes do commit inicial:

- uv sync --locked: aprovado, Python 3.11.1.
- Django check e makemigrations --check --dry-run: aprovados.
- spectacular --validate --fail-on-warn: aprovado, schema gerado localmente.
- 879 testes unit?rios aprovados (39 novos), sem servi?os.
- Mypy: 325 arquivos sem erros. Ruff lint/format e pre-commit aprovados.
- Primeira rodada focada: 142 testes aprovados, incluindo concorr?ncia/vig?ncia.
- Docker Compose isolado neg28-smoke: build, tr?s servi?os saud?veis,
  migrate duas vezes, initialize_customer_cpf_key duas vezes, ready 200, UID 10001.
  PostgreSQL 17 e Redis 7.4 reais, sem uso de SQLite para integra??o.

Integra??o completa, cobertura Linux e CI do commit est?o em valida??o. As
primeiras execu??es encontraram uma regress?o no mapeamento de erro de importa??o
(corrigida antes da cobertura Linux) e tr?s expectativas de testes que contavam
eventos de setup como se fossem muta??es da opera??o (corrigidas para comparar
com a contagem anterior). Essas execu??es n?o s?o declaradas aprovadas.
Os resultados finais ser?o registrados ap?s a conclus?o das verifica??es.

## Arquivos e limita??es

Novos: version_commands.py; version_lifecycle.py; effective_version.py; cinco
use_cases de versionamento; policy migration 0003 e audit migration 0013; tr?s
arquivos de integra??o e um unit?rio; ADR-017 e este relat?rio.
Modificados: port, entidades/exce??es, repository/model policy, serializers/views/
urls, permiss?es, handler de erros, cat?logo/servi?o de auditoria e README.

N?o h? matching, preced?ncia entre policies, c?lculos, ofertas, cancelamento de
agendamento, jobs, frontend ou IA. SQL privilegiado pode alterar conte?do e
contornar invariantes entre linhas; n?o h? garantia WORM/RLS. Pagina??o profunda
e valida??o SQL de cronologia t?m custo proporcional ao hist?rico; resultados
paginados podem mudar com inser??es concorrentes. Throughput do mesmo tenant ?
limitado pela estrat?gia Tenant-first existente.

NEG-29/30 podem consumir limites tipados; NEG-31/32 podem combinar a resolu??o
temporal individual com elegibilidade e preced?ncia. NEG-40/43 dever?o referenciar
o UUID/snapshot da vers?o e decidir sobre ofertas existentes; versionar sozinho
n?o revalida nem cancela ofertas. ADR-017 detalha os contratos e limites.
