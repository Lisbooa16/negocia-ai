# NEG-23 — Cadastrar contratos e dívidas

Data: 2026-12-09 (America/Sao_Paulo). Branch: `feat/NEG-23`.
Baseline: `d7b1f62aac330566414dd32f2cde9c621d948993`, confirmado após fetch de
`origin/develop`. Critérios consultados diretamente no Jira NEG-23. Sem merge.

## Implementação e modelos

O módulo debts agora cadastra contratos e dívidas, com saldo inicial versionado,
precisão monetária, integridade física composta e auditoria obrigatória.
Domínio Python puro, ports tipados, seis casos de uso e adapters Django seguem
os padrões NEG-21/22, reutilizando autorização, auditoria e normalização existentes.
Nenhuma dependência, frontend, alteração criptográfica ou migration histórica mudou.

| Entidade | Campos e responsabilidade |
| --- | --- |
| Contract | UUID id/tenant/creditor/customer; external_reference; created_at/updated_at UTC. Identidade e vínculos imutáveis; sem total/status artificial |
| Debt | UUID id/tenant/creditor/contract/portfolio; external_reference; original_amount/outstanding_amount Decimal; Currency BRL; due_date date; DebtStatus; balance_version; timestamps UTC. Customer derivado de Contract |
| DebtBalanceVersion | UUID id/tenant/debt; version; outstanding_amount; currency; status; occurred_at UTC; source INITIAL_REGISTRATION; actor_id opcional; external_update_reference opcional |

Todas são dataclasses frozen/slots. UUIDs, timestamps, referências e catálogos
são validados; repr omite referências e valores. Debt inicia OPEN/version=1, com
saldo positivo, podendo superar original. Snapshot inicial reproduz saldo, moeda,
status, versão e momento de criação. Não há operações normais de edição/exclusão
do histórico. OPEN exige saldo positivo, SETTLED zero, CANCELLED saldo não negativo;
transições não são implementadas. Original permanece positivo.

Decisões completas na [ADR-012](adr/ADR-012-contracts-debts-and-initial-financial-balance-history.md).

## Integridade monetária

JSON recebe strings decimais ASCII, no máximo 16 dígitos inteiros e duas casas,
sem expoentes, espaços ou separadores locais. O domínio exige Decimal finito,
faixa de persistência e escala compatível; rejeita float, int, bool, NaN/sNaN,
infinidades, zero inicial, negativos e overflow. Canonicalização usa contexto Decimal
próprio sem arredondar dígitos. Faixa inicial: 0.01 a 9999999999999999.99 BRL.
HTTP responde strings com duas casas, inclusive no valor máximo. Vencimento aceita
YYYY-MM-DD passado/futuro, rejeitando datetime e datas inexistentes.

PostgreSQL usa numeric(18,2), CHECKs com limite inferior e superior finito e regras
de saldo/status/moeda. NaN é rejeitado pela comparação com limite superior finito;
infinidades/overflow causam SQLSTATE 22003. SQL privilegiado pode arredondar escala
excessiva antes dos CHECKs: a rejeição de escala é garantia da aplicação.

## Constraints e evidências

| Constraint PostgreSQL | Garantia |
| --- | --- |
| customer_tenant_id_unique | Customer(tenant,id) referenciável |
| contract_reference_unique | Contract único por tenant/credor/referência |
| contract_tenant_creditor_id_uniq | Chave composta de Contract |
| debt_reference_unique | Debt única por tenant/credor/referência |
| debt_tenant_id_unique | Chave composta de Debt |
| balance_debt_version_unique | Uma versão por dívida |
| contract_tenant_creditor_fk | Contract(tenant,creditor) → Creditor(tenant,id) |
| contract_tenant_customer_fk | Contract(tenant,customer) → Customer(tenant,id) |
| debt_tenant_creditor_fk | Debt(tenant,creditor) → Creditor(tenant,id) |
| debt_tenant_contract_fk | Debt(tenant,creditor,contract) → Contract(tenant,creditor,id) |
| debt_tenant_portfolio_fk | Debt(tenant,creditor,portfolio) → Portfolio(tenant,creditor,id) |
| balance_tenant_debt_fk | Snapshot(tenant,debt) → Debt(tenant,id) |

`test_catalog_all_composite_keys` verificou em PostgreSQL real as seis definições
com colunas/tabelas corretas, `convalidated=true`, `condeferrable=false`,
`confdeltype=r` e `confupdtype=r`: RESTRICT em DELETE/UPDATE, sem deferimento.
A FK `portfolio_tenant_creditor_fk` permanece presente e validada.

Testes SQL/ORM verificam vínculos cross-tenant/cross-creditor, alteração de chaves
referenciadas, exclusão protegida, unicidade, NOT NULL e CHECKs. Cada teste de
violação esperada verifica nome exato ou SQLSTATE; dados independentes impedem que
duplicidade ou outra FK mascare a regra examinada. CHECKs de validade de status e
compatibilidade de saldo são separados para permitir diagnóstico independente.

Índices: Contract(tenant,created_at,id), (tenant,customer); prefixo da unicidade
cobre tenant/creditor. Debt(tenant,created_at,id), (tenant,contract),
(tenant,portfolio,status), (tenant,status,due_date); unicidade cobre tenant/creditor.
Índices convencionais das FKs são mantidos para joins e proteção dos pais; não há
índice isolado redundante de tenant. Snapshot usa unique(debt,version) e FK padrão.

## API, RBAC e isolamento

| Endpoint | Acesso |
| --- | --- |
| GET `/api/v1/tenants/{tenant_id}/contracts/` | Manager/Operator; creditor_id/customer_id |
| POST `/api/v1/tenants/{tenant_id}/contracts/` | Manager; creditor_id/customer_id/external_reference |
| GET `/api/v1/tenants/{tenant_id}/contracts/{contract_id}/` | Manager/Operator |
| GET `/api/v1/tenants/{tenant_id}/debts/` | Manager/Operator; creditor_id/customer_id/contract_id/portfolio_id/status/due_date_from/due_date_to |
| POST `/api/v1/tenants/{tenant_id}/debts/` | Manager; contract_id/portfolio_id/external_reference/original_amount/outstanding_amount/currency/due_date |
| GET `/api/v1/tenants/{tenant_id}/debts/{debt_id}/` | Manager/Operator |

Paginação SQL: count/offset/limit/results, ordem created_at/id, limite padrão 20,
máximo 100, offset não negativo. Filtros desconhecidos, UUIDs e intervalos inválidos
retornam 400. Customer de Debt é filtrado por join tenant-scoped com Contract.
Seletores ausentes/externos retornam página vazia indistinguível; detalhes retornam
404 equivalente. Não há consulta global para descobrir tenant de IDs enviados.

TenantContext é obrigatório em todas as operações. HTTP reutiliza
authorized_operation e revalidação de User/Membership/Tenant; sem bypass staff ou
superuser. SessionAuthentication, CSRF real, StrictSerializer e allowlists são
preservados. Respostas e erros têm no-store/private e X-Correlation-ID. Campos
gerados, vínculos não aceitos, status, versão e timestamps no body são rejeitados.
Não há PATCH/DELETE ou endpoint de histórico. Exemplos completos no README/OpenAPI.

## Concorrência, elegibilidade e atomicidade

Ordem global: Tenant → User → Membership → Creditor → Customer → Portfolio →
Contract → Debt → DebtBalanceVersion. Debt descobre credor por consulta preliminar
escopada sob lock de Tenant; bloqueia credor/carteira/contrato em ordem e revalida
vínculos e status. Credor é derivado do contrato, nunca autoridade do cliente.
Contract revalida credor e consumidor; não precisa consultar chave HMAC do CPF.
Recursos externos são ocultados antes de revelar incompatibilidade entre recursos.
Inativação posterior preserva histórico e leitura administrativa.

Corridas usam conexões independentes, Barrier/Event, timeout e evidência de espera
por lock em pg_stat_activity. Mesma referência no mesmo credor produz um sucesso,
um conflito e uma única auditoria de sucesso; Debt tem um único snapshot inicial.
Credores/tenants distintos permitem referências iguais. As duas ordens de commit
são verificadas para credor, carteira, suspensão, revogação e rebaixamento. Mudanças
administrativas nesses testes isolam o protocolo Tenant-first; regras dos respectivos
adapters continuam cobertas pelos testes existentes.

Debt, snapshot e debt.create são persistidos na mesma transação. Falha injetada na
dívida, no snapshot ou na auditoria e rollback externo removem o agregado inteiro.
Contract e contract.create também são atômicos. Nenhuma persistência obrigatória usa
on_commit. O log de sucesso existente ocorre após commit.

Auditoria evolui catálogos com CONTRACT/DEBT e ações explícitas; não armazena
CPF/fingerprint/nome/referência/valores/payload. Denials são registrados após rollback
com contexto comprovado, sem target externo. Tenant não autorizado gera evento
global. Somente a UNIQUE esperada é classificada como duplicidade; falhas inesperadas
de integridade e indisponibilidade de auditoria retornam 503 sanitizado.

## Migrations e arquivos

Novas migrations: debts 0004 (modelos/CHECKs/índices/chaves), debts 0005 (FKs físicas)
e audit 0007 (catálogos/CHECKs). Nenhuma migration histórica foi alterada. O teste de
banco populado NEG-22 preserva Tenant, Creditor, Customer, CustomerCPFKey, Portfolio,
User, Membership, Invitation, Session e AuditEvent, comparando conteúdo e repetindo
reversão/reaplicação em banco descartável sem registros financeiros novos. Banco
vazio é exercitado na criação do banco pytest e no smoke Compose.

| Área | Arquivos criados/modificados |
| --- | --- |
| Domínio | debts/domain/{contract,debt,balance_version,monetary_amount}.py; exceptions.py |
| Ports | debts/application/ports/{contract,debt}_repository.py |
| Casos de uso | create/get/list para contracts e debts, seis arquivos |
| Persistência | debts/infrastructure/django/models.py; duas migrations novas; repositories/django_{contract,debt}_repository.py |
| HTTP | {contract,debt}_{serializers,views}.py; financial_fields.py; urls.py |
| Segurança/auditoria | identity/domain/permissions.py; identity/interfaces/api/errors.py; audit/domain/enums.py; audit migration 0007 |
| Schema | config/settings/base.py, nomes explícitos de enums; schema.yml local regenerado (ignorado) |
| Testes | tests/unit/debts/test_financial.py; financial_helpers.py; test_financial_{api,constraints,concurrency,migrations,repositories}.py |
| Documentação | README.md; ADR-012; este relatório |

## Matriz de testes e validações

| Camada | Evidência |
| --- | --- |
| Unitários sem rede/banco/Redis | Decimal, limites/escala/especiais, UUID, timestamps, imutabilidade, estados, datas, snapshot, filtros, contexto/ports |
| HTTP PostgreSQL/Redis exclusivos | Manager/Operator, CSRF, sem bypass, isolamento, dados proibidos, round-trip máximo, duplicidade/audit, filtros, cache, correlation, falhas/rollback |
| Constraints PostgreSQL | Catálogo das seis FKs e preservação NEG-22; SQL/ORM com diagnóstico exato; CHECKs, NOT NULL, UNIQUE, overflow |
| Concorrência PostgreSQL | 24 casos com conexões independentes e evidência de lock; unicidade e duas ordens de status/autorização |
| Migrations | Banco vazio/populado NEG-22, preservação, reversão/reaplicação, sem pendências |
| Docker Compose isolado | Build/up --wait; migrate duas vezes; initialize_customer_cpf_key; check; readiness 200 |

Resultado final: **1.206 testes aprovados, nenhuma falha e nenhum skip**. Baseline
946 preservado; **260 testes novos**: 92 unitários e 168 de integração. Totais:
475 unitários e 731 de integração. São 31 arquivos novos e oito modificados.

| Comando/validação | Resultado real |
| --- | --- |
| `uv sync --locked` | 49 pacotes resolvidos; 48 verificados; lock preservado |
| `uv run python manage.py check` | Nenhum problema |
| `uv run python manage.py makemigrations --check --dry-run` | No changes detected |
| `uv run python manage.py spectacular --validate --fail-on-warn --file schema.yml` | Sem warnings/erros; schema local regenerado |
| `uv run pytest tests/unit -q` | 475 passaram em 2,69s, sem serviços |
| `uv run pytest tests/integration -q --tb=short` | 724 passaram em 196,48s; sete testes adicionais foram incluídos e aprovados na execução completa final abaixo |
| `uv run pytest --cov=src --cov-branch --cov-report=term-missing --cov-report=xml --junitxml=test-results.xml -q --tb=short` | 1.206 passaram em 246,60s; 475 unitários e 731 integrações |
| `uv run ruff check .` | All checks passed |
| `uv run ruff format --check .` | 303 arquivos formatados |
| `uv run mypy src` | Sem erros em 219 arquivos |
| `uv run pre-commit run --all-files` | Todos os hooks aprovados |
| Pre-commit com `--files` para arquivos novos ainda não rastreados | Hooks aplicáveis aprovados; YAML/TOML sem arquivos novos aplicáveis |
| `git diff --check` | Sem problemas |
| Compose `up --build --wait` | Build e três serviços saudáveis |
| Compose `exec -T api python manage.py migrate` duas vezes | Primeira aplicação completa; segunda sem migrations pendentes |
| Compose `exec -T api python manage.py initialize_customer_cpf_key` | Configuração sintética verificada |
| Compose `exec -T api python manage.py check` | Nenhum problema |
| `GET http://localhost:58023/health/ready/` | 200, `{"status":"ready"}` |

Cobertura combinada de linhas/branches: **96%**, contra 95% no baseline. Foram
3.539/3.669 linhas cobertas (96,46%) e 527/578 branches (91,18%). Contract e Debt
de domínio: 100%; DebtBalanceVersion: 96%; monetary_amount: 92%; parser HTTP
financial_fields: 100%. O trecho defensivo de exceção de quantização permanece
sem execução pelos valores válidos já limitados. Relatórios locais ignorados pelo
Git: `coverage.xml`, `.coverage` e `schema.yml`. O JUnit foi preservado em
`%TEMP%/neg23-test-results.xml` após a execução.

Infraestrutura exclusiva: containers `neg23-test-postgres` (PostgreSQL 17.12) e
`neg23-test-redis` (Redis 7.4.12), portas 55423/56423. Smoke em projeto Compose
separado `neg23-smoke`, porta 58023, banco/volume próprios e arquivo de ambiente
temporário com chave sintética. `.env` existente e os serviços originais foram
preservados. Serviços descartáveis desta tarefa foram removidos após a validação.
As validações acima são locais; não se infere aprovação remota do GitHub Actions.

## Limitações e próximos cards

### Revalidação da entrega em 2026-12-09

A implementação existente na branch foi revisada contra o texto solicitado e os
critérios atuais do Jira. `origin/develop` continua no baseline informado. Foram
reexecutados sync locked, os 475 testes unitários (2,52s), checks Django,
makemigrations, OpenAPI com fail-on-warn, Ruff, Mypy e pre-commit, incluindo
explicitamente os arquivos novos ainda não rastreados: todos aprovados. Ruff
format verificou 304 arquivos nesta execução.

A suíte completa com PostgreSQL 17.12 e Redis 7.4.12 exclusivos aprovou os
1.206 testes em 272,58s, com cobertura de 96% (3.539/3.669 linhas e 527/578
branches). Houve um PytestWarning no teardown: o comando de remoção do banco
descartável excedeu o statement_timeout. O aviso ocorreu após os testes, sem
falhas nas asserções; os recursos descartáveis são removidos pela limpeza dos
containers. O log está em `%TEMP%/neg23-revalidation.txt`.

A execução separada `uv run pytest tests/integration -q --tb=short` aprovou os
731 testes em 200,78s, sem warnings ou skips, usando outro banco descartável e
outro database Redis para não compartilhar estado com a execução de cobertura.
Log: `%TEMP%/neg23-integration-revalidation.txt`.

O smoke Compose foi repetido em projeto `neg23-validation`, com volume próprio,
porta 58023 e chave sintética temporária: build/up saudáveis, migrate duas vezes,
initialize_customer_cpf_key, check e readiness HTTP 200 aprovados. Consulta direta
ao pg_constraint confirmou novamente as seis FKs novas e a FK de Portfolio,
todas validadas, não diferíveis e RESTRICT para UPDATE/DELETE. Nenhuma configuração
do ambiente existente foi substituída. CI remoto não foi executado nesta revisão.

SQLite não prova locks, integridade composta ou precisão numeric do PostgreSQL.
SQL privilegiado pode mudar snapshots ou divergir projeção/histórico; as FKs não
garantem igualdade financeira entre tabelas. Snapshot append-only é protegido pelas
operações normais, sem triggers. Escala SQL excessiva pode ser arredondada pelo banco.
Tenant lock serializa escritas; offset profundo pode ser caro. As três definições
de jobs do CI foram preservadas; execução remota depende de publicação da branch.

NEG-26 reutilizará validação monetária, snapshots, projeção atual e ordem de locks
para transições e novas versões; NEG-24 reutilizará lookup escopado por referência e
ports de criação, com autorização e transações próprias. Não se implementaram
atualizações, importação, juros, desconto, pagamento ou negociação nesta entrega.
