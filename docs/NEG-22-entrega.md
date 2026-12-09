# NEG-22 — Cadastrar carteiras de cobrança

Data: 2026-12-09 (America/Sao_Paulo). Branch: `feat/NEG-22`.
Baseline: `f65eab33e3cf6e83d689cb1867de970eabbd3526`, confirmado em `origin/develop`.
Critérios consultados diretamente no Jira NEG-22. Sem merge automático.

## Implementação e decisões

Portfolio evolui debts, seguindo domínio Python puro, ports tipados, casos de uso,
adapter Django e interfaces DRF. A entidade frozen/slots contém UUID id, tenant_id,
creditor_id, referência técnica, nome, status e timestamps UTC. Somente nome/status
mudam nas operações normais. Nome preserva acentos e rejeita controles, com limite
255; referência ASCII usa a normalização de tenancy e limite 100, sem espaços
internos. Ambos removem espaços externos; referência fica em minúsculas. Nome e
referência não aparecem em repr. Nenhum novo pacote ou alteração criptográfica.

A [ADR-011](adr/ADR-011-collection-portfolios-and-composite-tenant-integrity.md)
documenta modelo, migrações, locks, tradeoffs e limites de segurança.

## Constraints e índices

| Objeto | Garantia |
| --- | --- |
| Creditor UNIQUE `(tenant_id, id)` | Chave física referenciada pela FK composta |
| Portfolio UNIQUE `(tenant_id, creditor_id, external_reference)` | Duplicidade limitada ao credor do tenant |
| Portfolio UNIQUE `(tenant_id, creditor_id, id)` | Preparação para FK de Debt no NEG-23 |
| `portfolio_tenant_creditor_fk` | Vínculo tenant/credor consistente; RESTRICT em UPDATE/DELETE; não deferível |
| FKs convencionais obrigatórias | Navegação Django, existência de Tenant/Creditor, PROTECT |
| CHECKs de Portfolio | ACTIVE/INACTIVE, nome não vazio, referência canônica e updated_at >= created_at |
| `(tenant_id, created_at, id)` | Ordenação e paginação SQL |
| `(tenant_id, creditor_id, status)` | Filtros operacionais por credor/status |

O índice isolado da FK de credor permite verificar referências durante operações
no pai; os índices com tenant à esquerda não o substituem. O índice tenant isolado
é omitido por redundância com índices existentes. Unicidades contendo UUID são
deliberadas para permitir futuras referências compostas.

Django 5.2 mantém os relacionamentos convencionais no estado ORM. Uma migration
RunPython com DDL condicionado ao vendor instala a FK física no PostgreSQL e a
remove na reversão. SQLite pula explicitamente essa DDL e não oferece garantia
composta equivalente. Outros backends falham explicitamente.

Evidência real obtida no PostgreSQL do Compose:

```text
creditor_tenant_id_unique           | convalidated=t | UNIQUE (tenant_id, id)
portfolio_tenant_creditor_fk        | convalidated=t | FOREIGN KEY (tenant_id, creditor_id)
  REFERENCES tenancy_creditor(tenant_id, id) ON UPDATE RESTRICT ON DELETE RESTRICT
portfolio_tenant_creditor_id_unique | convalidated=t | UNIQUE (tenant_id, creditor_id, id)
```

Os testes também verificam colunas/tabelas em pg_constraint, validação, ausência de
deferimento e SQLSTATE diagnóstico pelo nome exato da FK. INSERT via SQL/ORM,
UPDATE de tenant/credor e mudança do tenant do próprio credor são rejeitados por
`portfolio_tenant_creditor_fk`. Não há cascata nem exclusão física na API.

## Compatibilidade das migrations

Migrations novas: tenancy 0002 (chave composta de Creditor), debts 0002 (Portfolio),
debts 0003 (FK física) e audit 0006 (catálogo e constraints). Nenhuma migration
histórica foi alterada. Dependências garantem a chave referenciada antes da FK.
O banco vazio é coberto pela criação do banco de testes e pelo smoke isolado.

O roundtrip desde NEG-21 preserva Tenant, Creditor, Customer, âncora CPF, User,
Membership, Invitation, Session e AuditEvent, comparando conteúdo antes/depois.
Reversão e reaplicação são testadas em banco descartável sem carteiras. Rollback
destrutivo em produção com carteiras cadastradas não é procedimento recomendado.

## API, RBAC e isolamento

| Endpoint | Comportamento |
| --- | --- |
| GET `/api/v1/tenants/{tenant_id}/portfolios/` | count/offset/limit/results; creditor_id/status; ordem created_at/id |
| POST `/api/v1/tenants/{tenant_id}/portfolios/` | creditor_id/external_reference/name; 201, status ACTIVE |
| GET `/api/v1/tenants/{tenant_id}/portfolios/{portfolio_id}/` | Allowlist dos sete campos públicos; 200 |
| PATCH `/api/v1/tenants/{tenant_id}/portfolios/{portfolio_id}/` | name/status; ao menos um campo; 200 |

| Permissão | Manager | Operator |
| --- | --- | --- |
| portfolio:list | Sim | Sim |
| portfolio:read | Sim | Sim |
| portfolio:create | Sim | Não |
| portfolio:update | Sim | Não |

Resolver e authorized_operation existentes garantem User/Tenant/Membership ativos,
deny-by-default e ausência de bypass staff/superuser. Sessão e CSRF são exigidos nas
mutações. Contexto explícito obrigatório em todos os métodos; nenhum lookup global.
O repository é um adapter confiável, não uma fronteira independente de autenticação.

Serializers estritos rejeitam campos desconhecidos e alterações de identidade,
tenant/credor/referência/timestamps. Paginação SQL: offset >= 0, limit 1–100, padrão
20. Filtro de credor ausente/externo retorna página vazia; recurso individual
ausente/externo retorna o mesmo 404. Sem N+1 ou carregamento integral da tabela.
Respostas usam never_cache, no-store/private e X-Correlation-ID. OpenAPI descreve
os quatro endpoints, sessão/CSRF, enums, filtros, exemplos e erros sanitizados.

## Status, concorrência e auditoria

Criar e reativar exigem credor/tenant ativos. Credor inativo permite consultas,
alteração de nome e inativação. Inativar credor não altera carteiras em massa;
reativá-lo não muda status individuais. Histórico permanece. No-op preserva
updated_at e não gera evento de mutação; alteração conjunta gera um único evento.

Locks seguem Tenant → User → Membership → Creditor → Portfolio. O repository
revalida Tenant e Creditor dentro da transação. Atualização descobre creditor_id
por consulta escopada sob lock do Tenant, bloqueia Creditor e só então Portfolio,
revalidando a associação. Essa serialização por tenant preserva a arquitetura atual.

Concorrência usa PostgreSQL real, conexões independentes, Barrier/Event e observação
de bloqueio em pg_stat_activity. Cobre referência igual no mesmo credor, credores
distintos, tenants distintos, ambas as ordens de confirmação entre inativação do
credor e criação/reativação, suspensão de tenant, revogação/rebaixamento de membership
e atualizações simultâneas sem perda de campos. Sleeps apenas espaçam a consulta de
estado de bloqueio; não constituem a prova de bloqueio.

Eventos portfolio.create/update com target PORTFOLIO são obrigatórios na mesma
transação da mutação. Falha de auditoria reverte a escrita; rollback externo remove
escrita/evento e logs de sucesso só publicam após commit. Negações usam motivos
controlados após rollback e contexto previamente autorizado; alvo externo nunca é
registrado como recurso autorizado. Sem nome, referência, payload ou valores livres.
Ação explícita no request evita classificações como Customer/Creditor. Erros de
domínio em GET não dependem de audit_action de mutação.

Somente a constraint esperada de referência vira duplicidade/409; demais violações
de integridade viram 503 sanitizado. Payload/filtros inválidos: 400; autorização e
CSRF: 403; recurso ausente/externo: 404; credor inativo: 409; auditoria: 503.

## Testes e validações

Foram adicionados **141 testes**: 53 unitários e 88 de integração. Total final:
**946 aprovados**, com 383 unitários e 563 de integração, preservando os 805 cenários
do baseline. PostgreSQL 17 e Redis 7.4 exclusivos desta tarefa foram executados nos
containers `neg22-test-postgres` e `neg22-test-redis`, portas locais 55422 e 56422.

| Validação executada | Resultado real |
| --- | --- |
| `uv sync --locked` | Aprovado; lock/dependências preservados |
| `uv run python manage.py check` | Sem problemas |
| `uv run python manage.py makemigrations --check --dry-run` | Nenhuma mudança pendente |
| `uv run python manage.py spectacular --validate --fail-on-warn --file schema.yml` | Aprovado sem warnings; schema gerado ignorado pelo Git |
| `uv run pytest tests/unit -q --tb=short` | 383 aprovados |
| `uv run pytest tests/integration -q --tb=short` | 560 aprovados antes das três regressões finais; todas as 563 integrações incluídas na execução final completa |
| `uv run pytest --cov=src --cov-branch --cov-report=term-missing --cov-report=xml -q --tb=short` | 946 aprovados em 179,35 s; **95%** global, incluindo branches |
| `uv run ruff check .` | Aprovado |
| `uv run ruff format --check .` | 273 arquivos formatados |
| `uv run mypy src` | 197 arquivos sem erros |
| `uv run pre-commit run --all-files` | Todos os hooks aprovados |
| SQLite: `uv run pytest tests/integration/debts -k portfolio -q --tb=short` | 67 aprovados, 21 ignorados por exigirem PostgreSQL; migrations reversíveis também aprovadas |

Cobertura: 2.970 statements, 114 não cobertos, 470 branches, 19 branches parciais.
Domínio Portfolio, quatro casos de uso, DTOs/port e interfaces HTTP de Portfolio:
100%. Repository Portfolio: 95%. Relatório XML local em `coverage.xml` (ignorado
pelo Git); módulos de configuração executados por subprocessos continuam fora da
medição principal, conforme baseline.

`docker compose up --build --wait`, duas execuções de `migrate` e `check` passaram
no projeto local existente. `initialize_customer_cpf_key` retornou explicitamente
“Customer identity configuration unavailable”: a chave e a versão CPF estavam
ausentes naquele ambiente. Nenhum segredo ou âncora existente foi substituído.

Também foi executado o fluxo completo em um projeto **isolado** `neg22-smoke`, com
banco/volume novos e chave pública sintética exclusivamente de teste em settings
local: build/healthchecks, migrations de banco vazio, segunda migration idempotente,
`initialize_customer_cpf_key` duas vezes e `check` passaram. Essa chave não é
configuração de produção. O smoke isolado não altera a configuração local existente.

Os três jobs do GitHub Actions são preservados sem enfraquecer verificações:
Fast quality checks, Backend Validation e Docker Smoke Test. O resultado remoto
deve ser consultado nos checks do PR associado a `feat/NEG-22`; os números acima
são resultados locais efetivamente observados. Nenhum merge automático é realizado.

## Limitações e integração futura

SQLite não comprova FK composta ou locks. Serialização por tenant reduz throughput;
paginação offset pode deslocar resultados durante mutações e custa mais em páginas
profundas. Administradores do banco podem alterar schema; privilégios operacionais,
RLS e retenção continuam decisões de implantação. Sintaxe não comprova que uma
referência esteja livre de informação pessoal. Auditoria de negações é best effort
quando o armazenamento está indisponível, conforme o serviço existente.

NEG-23 pode usar a chave `(tenant_id, creditor_id, id)` para a futura FK de Debt e
deve verificar a cadeia ativa antes de criar dívidas. NEG-24 pode reutilizar a busca
interna por referência dentro do tenant/credor, compondo autorização, elegibilidade
e auditoria transacional. Não foram implementados Contract, Debt, CSV, políticas,
negociação, classificação automática, frontend ou transferência de carteiras.

## Arquivos

Criados: domain/portfolio.py; port portfolio_repository.py; quatro casos de uso de
Portfolio; django_portfolio_repository.py; portfolio_serializers.py;
portfolio_views.py; quatro migrations citadas acima; ADR-011; este relatório;
test_portfolio.py (unitário); portfolio_helpers.py; testes de integração de API,
persistência, concorrência e migrations de Portfolio.

Modificados: README; enums de auditoria; serviço de auditoria (motivo controlado
para erros de contexto de leitura); exceções debts; models debts/tenancy; urls debts;
permissões identity; exception handler compartilhado. CI, configurações de qualidade,
dependências, testes anteriores e estratégia criptográfica permanecem preservados.
