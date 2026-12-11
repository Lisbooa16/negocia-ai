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

Foram adicionados **169 testes: 39 unit?rios e 130 de integra??o**, elevando o
baseline de 2.067 para **2.236 testes: 879 unit?rios e 1.357 de integra??o**.

| Valida??o | Resultado real |
| --- | --- |
| uv sync --locked | Aprovado, Python 3.11.1 |
| Django check | Aprovado |
| makemigrations --check --dry-run | Sem pend?ncias |
| spectacular --validate --fail-on-warn | Aprovado, sem warnings |
| pytest tests/unit | 879 aprovados localmente e no CI, sem servi?os |
| Integra??o focada final | 130 aprovados em PostgreSQL 17/Redis 7.4 reais |
| Su?te completa com --cov=src --cov-branch | 2.236 aprovados no CI Linux, sem skips |
| Cobertura global | 96% com branches, preservando o baseline |
| Mypy | 325 arquivos sem erros |
| Ruff lint/format e pre-commit --all-files | Aprovados |
| Docker Compose isolado | Build, tr?s servi?os saud?veis, migrations e chave de CPF repetidas, ready 200, UID 10001 |

[CI da implementa??o c9ee2c8](https://github.com/Lisbooa16/negocia-ai/actions/runs/48689482993):
os tr?s jobs passaram (Fast quality checks, Backend Validation, Docker Smoke
Test). Backend Validation confirmou 2.236 testes em 252,62 segundos e 96% de
cobertura, migrations sem pend?ncias e OpenAPI validado. O smoke do CI tamb?m
verificou indisponibilidade/restaura??o de PostgreSQL/Redis e conex?es reais.
Nenhum job existente foi alterado; o workflow foi acionado manualmente, sem PR.

O ajuste final 4e11302 remove apenas um ?ndice redundante, reutilizando o ?ndice
?nico parcial. A verifica??o local de migrations/Ruff passou ap?s esse ajuste.
[CI do ajuste final](https://github.com/Lisbooa16/negocia-ai/actions/runs/48689977054)
**aprovado integralmente no commit 4e11302**: Fast quality checks, Backend
Validation e Docker Smoke Test passaram. A su?te final confirmou novamente
2.236 testes aprovados, sem skips, 96% de cobertura e migrations/OpenAPI v?lidos.
O commit posterior altera somente este relat?rio para registrar a evid?ncia.

As tentativas iniciais s?o distintas da evid?ncia aprovada: a integra??o local
com c?digo anterior ?s corre??es terminou com 1.348 aprova??es e quatro falhas
(um mapeamento de erro de importa??o e tr?s contagens de auditoria no setup).
Todas foram corrigidas antes do commit c9ee2c8. Houve timeout de 2 segundos na
remo??o do banco descart?vel; uma tentativa de reutiliz?-lo falhou por banco
inv?lido, sendo recriado. A rodada limpa dos 130 novos testes passou. A cobertura
local Linux, iniciada com as tr?s expectativas antigas, foi interrompida ap?s o
CI completo aprovado; ela n?o ? usada para declarar cobertura/sucesso. A evid?ncia
completa v?lida ? a execu??o Linux do GitHub acima. Recursos Docker criados nesta
valida??o foram removidos ao final, sem alterar ambientes existentes.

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


## Corre??o da revis?o P2 ? consist?ncia de leitura concorrente

As tr?s consultas de vers?es agora mant?m os locks Tenant-first da autoriza??o
at? terminar a leitura do root, valida??o do hist?rico e sele??o/pagina??o.
Publica??o, cria??o de revis?o e mudan?a de enabled n?o podem confirmar entre
essas consultas. A checagem published_at <= policy.updated_at permanece ativa.
N?o houve altera??o de permiss?o, isolamento global, API, schema ou migration.
O custo ? serializar tamb?m essas leituras administrativas no mesmo tenant.

Seis novos testes PostgreSQL usam conex?es independentes, Events e evid?ncia de
lock para tentar publica??o/desabilita??o exatamente ap?s hidratar o root.
Verificam a resposta coerente anterior ao commit e a leitura subsequente do novo
estado, cobrindo listagem, detalhe e get_effective_version. O total passa para
2.242 testes (879 unit?rios e 1.363 integra??es). Os seis testes concorrentes
passaram em PostgreSQL 17 real, e os 879 unit?rios, Ruff e Mypy tamb?m passaram.
A primeira tentativa local de integra??o ocorreu antes de o PostgreSQL terminar
a inicializa??o e falhou na conex?o; essa tentativa n?o ? evid?ncia de sucesso.
A su?te focada completa passou: **286 testes aprovados**. Django check,
makemigrations --check --dry-run e OpenAPI sem warnings tamb?m passaram.

[CI da corre??o b5b87a7](https://github.com/Lisbooa16/negocia-ai/actions/runs/48696447925):
**os tr?s jobs passaram**, com **2.242 testes aprovados, sem skips, e 96% de
cobertura global**. Fast quality checks confirmou os 879 unit?rios, Mypy e
pre-commit; Backend Validation confirmou su?te completa, migrations e OpenAPI;
Docker Smoke Test confirmou containers, migrations e healthchecks. Uma execu??o
manual duplicada foi cancelada, mantendo como evid?ncia o workflow do PR acima.
Os containers locais tempor?rios foram removidos. O commit posterior registra
somente esta evid?ncia no relat?rio, sem altera??o funcional adicional.

Corre??o enviada ? branch feat/NEG-28 e ao PR #19 existente, sem criar outro PR,
publicar coment?rios de revis?o ou realizar merge.
