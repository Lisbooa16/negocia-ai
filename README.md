# Negocia AI

## Consumer Portal & Backoffice — NEG-9

SPA React/TypeScript em `frontend/`, integrada ao Django por REST same-origin.
Portal consumidor na release 1.0 (NEG-54/55); gestão e recuperação financeira na
release 1.1 (NEG-56/57). Regras financeiras permanecem no backend.

```powershell
docker compose up -d --build
# http://localhost:8080 — frontend estático e proxy
# Para desenvolvimento com Vite e a API em :8000:
cd frontend
npm ci
npm run dev
```

Rotas: `/consumer`, `/consumer/debts/:id`, `/consumer/negotiations/:id`,
`/consumer/agreements`, `/consumer/agreements/:id` e `/backoffice` com carteiras,
dívidas, importações, políticas e dashboard. Staff usa sessão e memberships
existentes; não há cadastro público. O acesso público consumidor e o Pix real
continuam bloqueados até homologação de identidade/delivery/provedor.

`npm run typecheck`, `npm run lint`, `npm run test:coverage`, `npm run build` e
`npm run e2e` executam as verificações do frontend. OpenAPI exportado pelo Django
em `frontend/openapi.yaml` gera tipos com `npm run api:generate`. Nenhuma variável
VITE contém segredos; o dev proxy aceita API_PROXY_TARGET no processo Node local.

Detalhes e composição E2E exclusivamente sintética:
[runbook](docs/NEG-9-runbook.md), [ADR-028](docs/adr/ADR-028-react-consumer-and-backoffice.md),
[métricas v1](docs/NEG-57-metricas-v1.md) e [relatório](docs/NEG-9-entrega.md).

## Payment Management — NEG-8

Infraestrutura local para cobrança Pix independente de provedor, reserva idempotente
PostgreSQL, recuperação de timeout/crash, inbox autenticada por port, fatos financeiros
append-only, conciliação/alocação exata e projeção de parcelas separada do cronograma.
AgreementLifecycle usa evidência persistida; quitação grava um hold que impede nova
negociação até reconciliação autorizada do saldo original. A dívida não é baixada.

**Pix real, webhook de fornecedor, conta comercial e publicação externa permanecem
indisponíveis.** O fornecedor e as regras comerciais exigem aprovação/homologação;
NEG-25 continua fechado. Fakes existem exclusivamente nos testes. Não habilitar
emissão real substituindo adapters por simulações.

Aplicar todas as migrations antes de servir. Comandos internos limitados:

```sh
uv run python manage.py recover_payments projections --limit 100
uv run python manage.py recover_payments charges --limit 100
uv run python manage.py recover_payments transactions --limit 100
uv run python manage.py recover_payments inbox --limit 100
uv run python manage.py process_overdue_installments --limit 100
uv run python manage.py dispatch_payment_events --origin PAYMENTS --limit 100
```

Usar settings/ambiente dedicado e cursores conforme o [runbook](docs/NEG-8-runbook.md).
Sem tolerância versionada aprovada, não há classificação de atraso por padrão.
Não reverter schema financeiro após existirem fatos/configurações/evidências.
Contrato, testes, métricas e limitações: [NEG-8](docs/NEG-8-entrega.md) e
[ADR-027](docs/adr/ADR-027-recoverable-payment-management.md).

Benchmarks sintéticos e corridas adicionais podem ser executados explicitamente com
`uv run pytest docs/benchmarks -q -s`, usando PostgreSQL/Redis dedicados pelas variáveis
TEST_DATABASE_URL/TEST_REDIS_URL. Não são SLA nem prova de gateway real.

## Agreement Management — NEG-7

Formalização interna atômica da opção corrente: consentimento explícito com
hash SHA-256 dos termos v1, acordo PENDING_PAYMENT, cronograma copiado do snapshot,
histórico, idempotência PostgreSQL, auditoria e AgreementCreated na outbox durável.
Exato, pagável e ajuste assinado são preservados sem nova conversão monetária.
Aplicar todas as migrations antes de servir. O gate do NEG-6 consulta acordos reais;
PENDING_PAYMENT/ACTIVE/OVERDUE impedem nova formalização para a mesma dívida.

Rotas sob `/api/v1/consumer/`:

- `GET negotiations/{session_id}/offers/{revision_id}/options/{option_id}/terms/`.
- `POST negotiations/{session_id}/accept/`, com CSRF e `Idempotency-Key` UUID.
- `GET agreements/{agreement_id}/` e `GET agreements/{agreement_id}/receipt/`.

O aceite recebe somente `expected_session_version`, `offer_revision_id`,
`offer_option_id`, `terms_schema_version`, `terms_hash` e `accepted: true`.
Campos financeiros, canal e identidade não são aceitos no payload. Replay com
credencial válida devolve o acordo original e é auditado. O comprovante JSON
imutável continua acessível ao titular após encerramento da dívida e mudanças de
política, sem enfraquecer a visibilidade OPEN das APIs de dívidas.

O acesso público continua **bloqueado pelo NEG-25**. O serviço interno de ciclo de
vida exige autoridade/fatos confiáveis e sua composição padrão recusa transições.
A entrega original do NEG-7 não incluía pagamentos; a infraestrutura local NEG-8
está descrita acima. Pix real, baixa, PDF e assinatura digital continuam indisponíveis.
Não reverter as migrations após existirem acordos reais ou novos eventos de
auditoria; preservar o schema e os registros no rollback operacional.

Detalhes: [entrega NEG-7](docs/NEG-7-entrega.md) e
[ADR-026](docs/adr/ADR-026-atomic-agreement-management.md).
Correções de payload, histórico de regras, lookup e cobertura:
[revisão PR #26](docs/NEG-7-revisao-PR26.md). A migration 0005 exige versão de regra
em quebra/cancelamento e não pode ser revertida se isso descartar versões registradas.

## Negotiation Engine — NEG-6 (em validação)

Sessões persistentes, elegibilidade, ofertas iniciais, contrapropostas, estados,
validade/refresh e histórico autenticado usam o Pricing Engine existente. Aplicar
migrations antes de servir. `NEGOTIATION_TTL_SECONDS` tem padrão 604800 (sete dias).
Contrapropostas usam `NEGOTIATION_IDEMPOTENCY_HMAC_KEYS` (mapa JSON versão → chave)
e `NEGOTIATION_IDEMPOTENCY_HMAC_ACTIVE_VERSION`. Cada chave independente tem pelo
menos 32 caracteres. Conservar chaves anteriores para replay; a variável legada
`NEGOTIATION_IDEMPOTENCY_HMAC_KEY` atende registros antigos. Configuração ausente
ou chave histórica indisponível falha com 503. Ver [rotação e retenção](docs/NEG-6-revisao-PR25.md).
A busca financeira roda fora dos locks, entre captura e revalidação transacionais;
COUNTER exige autocommit no chamador (sem `atomic()` ou `ATOMIC_REQUESTS`).

Rotas de consumidor sob `/api/v1/consumer/`: `debts/{id}/negotiations/`,
`negotiations/{id}/`, `eligibility/`, `offers/initial/`, `offers/counter/`,
`offers/current/`, `offers/refresh/`, `close/`, `handoff/` e `history/`.
Comandos exigem CSRF e, salvo avaliação de elegibilidade, `Idempotency-Key` UUID.
Staff consulta somente histórico em
`/api/v1/tenants/{tenant_id}/negotiations/{id}/history/`, com permissão explícita.

Acesso público permanece bloqueado pelo NEG-25. O gate de acordos usa a fonte
PostgreSQL do NEG-7 e falha fechado quando não consegue validar o estado.
Aceite e acordos internos são descritos acima; pagamentos dependem do NEG-8.
Detalhes, evidências e critérios ainda pendentes:
[relatório NEG-6](docs/NEG-6-entrega.md) e [ADR-025](docs/adr/ADR-025-negotiation-engine.md).

## Acesso autorizado de consumidores — NEG-25

O módulo `consumer_access` separa consumidor de staff: não cria User/Membership,
não usa CPF como senha e não aceita sessão administrativa como autenticação de
consumidor. Acesso público **desabilitado**: `CONSUMER_ACCESS_ENABLED=false`.
Habilitar a flag no startup é rejeitado enquanto não houver integrações reais
aprovadas de verificação de identidade e entrega segura. Fakes existem só nos testes.
KYC e autenticação pública não estão concluídos.

Após evidência autenticada por `IdentityVerifier`, uma verificação vinculada ao
Customer/tenant permite grant aleatório de uso único (600 segundos). O port
`SecureGrantDelivery` exige canal previamente verificado; não aceita contato
arbitrário. O exchange consome grant, cria sessão e grava auditoria na mesma
transação. A sessão tem validade absoluta de até 1800 segundos, limitada pela
verificação, sem renovação automática. Só digests SHA-256 de credenciais com 256
bits são persistidos. Falha de entrega revoga o grant; falha de auditoria impede
emissão, exchange e liberação de dados financeiros.

| Método | Endpoint sob `/api/v1/consumer/` |
| --- | --- |
| GET | `auth/csrf/` |
| POST | `auth/exchange/` |
| POST | `auth/logout/` |
| GET | `debts/` |
| GET | `debts/{debt_id}/` |

Exchange recebe somente `{"token":"<credencial temporária>"}` no JSON, nunca na
URL; corpo limitado a 1024 bytes. Os POSTs validam CSRF explicitamente antes das
quotas. O cookie exclusivo `negocia_consumer_session` é HttpOnly, Secure por padrão,
SameSite=Lax, host-only, Path=/api/v1/consumer/, Max-Age limitado à validade restante.
Staff e consumidor podem coexistir. Logout revoga somente a sessão de consumidor,
mesmo se sua auditoria estiver indisponível, e remove o cookie no mesmo escopo.
Revogação de grant/verificação e suspensão do tenant bloqueiam a próxima consulta.
Não há endpoint ou comando operacional irrestrito de emissão/revogação.

Redis usa namespace `consumer-access` e chave independente `CONSUMER_RATE_HMAC_KEY`
(mínimo 32 caracteres; sem fallback de segredo). Exchange: 5 por identificador e
10 por REMOTE_ADDR em 300 segundos; consultas: 120 por sessão e 300 por origem no
mesmo período, com quotas separadas. Redis/chave indisponível: 503; quota excedida:
429 + Retry-After. X-Forwarded-For arbitrário é ignorado. O proxy deve limitar corpos
a 1024 bytes e servir HTTPS; os endpoints permanecem bloqueados até a integração.

O contexto autenticado deriva da sessão persistida e é revalidado pelo leitor SQL.
Filtros de tenant/customer/CPF são rejeitados. Somente dívidas OPEN do próprio
consumidor em tenant/credor/carteira ativos aparecem, ordenadas por created_at/id,
com paginação SQL (20 por padrão, máximo 100). UUID externo, oculto e inexistente:
mesmo 404. Campos: id, creditor_name (display_name, fallback legal_name), saldo BRL
como string com duas casas, vencimento e balance_version vigente. Referência de
contrato é omitida por falta de estratégia de apresentação aprovada. A projeção é
comparada ao último snapshot em SQL; divergência retorna 503 sem dados ou reparo.
A visibilidade não constitui elegibilidade para negociação.

Auditoria tipada distingue STAFF/CONSUMER/SYSTEM/DECLARED/ANONYMOUS e preserva
semântica histórica. CONSUMER tem UUIDs técnicos próprios, sem User fictício. FKs
compostas PostgreSQL validadas e não diferíveis ligam verificação/customer,
grant/verificação, sessão/grant e ator de auditoria/sessão ao tenant correto.
Constraints garantem estados, timestamps, digests únicos e uma sessão por grant.
As constraints financeiras anteriores, inclusive V1 OPEN, são mantidas.

Respostas são private/no-store, Vary: Cookie e X-Correlation-ID gerado pelo servidor.
Auditoria não contém CPF, credencial, digest, valores, payload ou evidência bruta.
Requisições já autorizadas podem terminar após uma revogação posterior; não há
cancelamento retroativo. SQL privilegiado ainda pode alterar registros; não há RLS.
Antes do piloto: aprovar provedor, canal, autoridade operacional, reconciliação de
entrega, retenção, gestão de segredos, controles de privacidade e capacidade das
quotas. Não há declaração de conformidade integral LGPD. NEG-54 poderá usar esses
contratos para a UX do portal após resolver essas dependências.

Detalhes e evidências: [ADR-015](docs/adr/ADR-015-consumer-identity-and-authorized-debt-access.md)
e [entrega NEG-25](docs/NEG-25-entrega.md).

## Importação atômica CSV — NEG-24

Managers autenticados importam carteiras com sessão e CSRF:

```sh
curl -b cookies.txt -H 'X-CSRFToken: <token>' -H 'Idempotency-Key: import-2026-001' \
  -F 'file=@docs/examples/portfolio-import-v1.csv' \
  https://localhost/api/v1/tenants/<tenant_id>/portfolios/<portfolio_id>/imports/
```

Consultar resumo: `GET /api/v1/tenants/{tenant_id}/portfolios/{portfolio_id}/imports/{batch_id}/`.
`debt:import` e `debt:import:read` são exclusivas de Manager; Operator não importa
nem consulta relatórios. A importação compõe criação de consumidores, contratos e
dívidas. Sem bypass de staff/superuser. Respostas são private/no-store com
X-Correlation-ID. O relatório contém apenas UUID, status COMPLETED, schema v1,
contadores e timestamps; nenhum CPF, nome, valor, chave ou arquivo original.

CSV UTF-8 (BOM opcional), vírgula, LF/CRLF, aspas convencionais e cabeçalho exato:

```csv
cpf,full_name,contract_reference,debt_reference,original_amount,outstanding_amount,due_date
```

Todos os campos obrigatórios. BRL implícito; valores positivos com ponto e até duas
casas; datas YYYY-MM-DD. [Exemplo sintético](docs/examples/portfolio-import-v1.csv).
Rejeita fórmulas (=,+,-,@ após espaços), controles, quebras internas, linhas vazias,
cabeçalhos/colunas divergentes, CPF inválido e duplicidade de dívida no arquivo.

| Variável | Padrão | Máximo permitido |
| --- | --- | --- |
| IMPORT_MAX_FILE_BYTES | 2097152 | 2097152 |
| IMPORT_MAX_ROWS | 1000 | 1000 |
| IMPORT_MAX_ERRORS | 100 | 100 |
| IMPORT_MAX_FIELD_CHARS | 1024 | 1024 |
| IMPORT_RATE_LIMIT_ACTOR | 10 | 1000 |
| IMPORT_RATE_LIMIT_TENANT | 30 | 10000 |
| IMPORT_RATE_LIMIT_WINDOW_SECONDS | 3600 | 86400 |

Todas devem ser positivas. Redis usa a configuração existente LOGIN_REDIS_URL
(derivada de REDIS_URL; TEST_REDIS_URL nos testes), com namespace próprio, quotas
atômicas por ator e tenant e TTL. Somente POST autenticado, autorizado e com CSRF
válido consome quota; replays também consomem tentativas. GET, OPTIONS e POST com
CSRF inválido não consomem quota. Indisponível:
503. Quota excedida: 429 e Retry-After. Upload limitado em memória por handler
exclusivo; proxy de produção deve limitar corpo multipart a limite do arquivo +
65536 bytes (2162688 por padrão). Não há armazenamento persistente do CSV.

Qualquer erro reverte o lote inteiro, inclusive eventos de sucesso. Erros 400
retornam `invalid_import`, lista limitada de `{line,field,code}` e `truncated`, sem
conteúdo submetido. Linha 1 é cabeçalho. Bytes excedidos: 413; conflito: 409;
recurso externo/inexistente: 404; autorização/CSRF: 403; dependências: 503.

Mesma chave normalizada e mesmos bytes retornam 200/replayed=true e o mesmo batch;
novo lote retorna 201. Conteúdo válido diferente sob a mesma chave retorna 409.
CSV malformado tem precedência sobre replay/conflito. Falhas não consomem a chave.
BOM ou newline diferente muda o HMAC. Nova chave continua deduplicando pelo domínio.
O HMAC separa domínio de CPF/âncora e inclui tenant/carteira/versão/bytes exatos;
usa a chave CPF já verificada, nunca SECRET_KEY. Rotação futura deverá considerar
identidades e replays antigos. Inicialize a âncora explicitamente antes de importar.

Consumidores existentes preservam nomes e timestamps; nomes conflitantes no próprio
arquivo são rejeitados. Contratos preservam consumidor e credor. Dívidas existentes
são comparadas ao snapshot inicial V1, preservando saldo atual, versão, vencimento,
carteira e estados terminais. Reimportar nunca restaura saldo nem cria versões.
Ausência/inconsistência de V1: 503, sem reparo automático.

A transação serializa escritas por tenant e mantém auditoria por criação mais resumo.
Isso tem custo proporcional ao lote e pode bloquear outras escritas do mesmo tenant.
Lotes maiores exigirão estudo de fila, storage temporário controlado e processamento
assíncrono. Consulte [ADR-014](docs/adr/ADR-014-atomic-csv-portfolio-imports.md) e
[entrega NEG-24](docs/NEG-24-entrega.md) para constraints, custos e validação.


## Atualizações versionadas de saldo — NEG-26

Managers podem registrar ajustes, baixas administrativas e cancelamentos em
`POST /api/v1/tenants/{tenant_id}/debts/{debt_id}/balance-updates/`.
Managers e Operators consultam o histórico em
`GET /api/v1/tenants/{tenant_id}/debts/{debt_id}/balance-versions/`.
Ambos exigem sessão e vínculo ativo no tenant ativo; mutações exigem CSRF.
Não há bypass de staff/superuser. Respostas incluem `X-Correlation-ID` gerado
pelo servidor e `Cache-Control: no-store, private`.

```json
{"expected_version":1,"external_update_reference":"update-001","outstanding_amount":"4500.00","status":"OPEN","source":"EXTERNAL","reason_code":"CREDITOR_BALANCE_UPDATE"}
```

Nova alteração retorna 201 com `replayed:false` e `snapshot`. Repetir a mesma
intenção e chave retorna 200 com `replayed:true` e o snapshot histórico original,
mesmo após alterações posteriores. A dívida atual permanece na última versão.
Chaves são técnicas, normalizadas, sem dados pessoais, até 100 caracteres e
únicas por dívida no PostgreSQL. Valores como `"4500"` e `"4500.00"` são equivalentes.
Somente operações confirmadas reservam a chave; rollback permite nova tentativa.

| Estado solicitado | Saldo e motivo |
| --- | --- |
| OPEN | String decimal positiva, diferente do saldo atual; BALANCE_CORRECTION ou CREDITOR_BALANCE_UPDATE |
| SETTLED | `"0.00"`; SETTLEMENT_CONFIRMED |
| CANCELLED | Omitir outstanding_amount, inclusive null é rejeitado; CREDITOR_CANCELLATION ou INVALID_DEBT |

Origem: MANUAL ou EXTERNAL, declarada por Manager. Baixa não processa pagamento.
Cancelamento preserva o saldo bloqueado e o histórico. SETTLED/CANCELLED são
terminais. Credor/carteira inativos permitem administração e histórico sem
reativação; tenant suspenso bloqueia ambos. Não há cálculos de juros ou acordos.

`expected_version` é inteiro JSON estrito positivo; valores monetários são strings
com até duas casas, sem expoente ou arredondamento. A moeda permanece BRL.
Campos desconhecidos são rejeitados. HTTP 409 distingue `version_conflict`,
`idempotency_conflict`, `invalid_transition` e `no_change`. Histórico divergente
retorna 503 `financial_state_unavailable`, sem reparo automático. Falhas de auditoria
ou persistência retornam 503 e revertem snapshot, projeção e evento juntos.

Histórico: `?limit=20&offset=0`, limite 1–100, offset não negativo, ordem version DESC,
paginação SQL e campos anteriores nulos em V1. Dívida externa/inexistente retorna
404 indistinguível. Não há edição/exclusão de snapshots por API.

Aplicar `uv run python manage.py migrate` antes de servir a atualização. Migrations
são aditivas e preservam V1. Rollback de schema com V2+ pode destruir campos ou
ser incompatível com os novos dados; usar correções progressivas em produção.
Locks seguem Tenant → User → Membership → Debt. SQL privilegiado ainda pode
contornar imutabilidade e igualdade entre tabelas; não há triggers ou RLS.

Decisões e validações: [ADR-013](docs/adr/ADR-013-versioned-debt-balance-updates-and-idempotency.md)
e [entrega NEG-26](docs/NEG-26-entrega.md).

## Contratos, dívidas e saldo inicial — NEG-23

O módulo debts cadastra Contract, Debt e DebtBalanceVersion inicial, com valores
exatos, vínculos compostos e auditoria transacional. Consulte a
[ADR-012](docs/adr/ADR-012-contracts-debts-and-initial-financial-balance-history.md)
e o [relatório NEG-23](docs/NEG-23-entrega.md).

| Endpoint | Contrato |
| --- | --- |
| GET `/api/v1/tenants/{tenant_id}/contracts/` | Filtros creditor_id/customer_id; count/offset/limit/results |
| POST `/api/v1/tenants/{tenant_id}/contracts/` | creditor_id/customer_id/external_reference; 201 |
| GET `/api/v1/tenants/{tenant_id}/contracts/{contract_id}/` | id/creditor_id/customer_id/external_reference/created_at/updated_at |
| GET `/api/v1/tenants/{tenant_id}/debts/` | Filtros creditor_id/customer_id/contract_id/portfolio_id/status/due_date_from/due_date_to |
| POST `/api/v1/tenants/{tenant_id}/debts/` | Payload abaixo; 201, OPEN, balance_version=1 |
| GET `/api/v1/tenants/{tenant_id}/debts/{debt_id}/` | id/creditor_id/contract_id/portfolio_id/referência/valores/moeda/vencimento/status/versão/timestamps |

| Permissões | Manager | Operator |
| --- | --- | --- |
| contract:list/read; debt:list/read | Sim | Sim |
| contract:create; debt:create | Sim | Não |

Exemplo sintético de POST Contract:

```json
{"creditor_id":"00000000-0000-4000-8000-000000000001","customer_id":"00000000-0000-4000-8000-000000000002","external_reference":"contract-001"}
```

Exemplo sintético de POST Debt:

```json
{
  "contract_id": "00000000-0000-4000-8000-000000000003",
  "portfolio_id": "00000000-0000-4000-8000-000000000004",
  "external_reference": "debt-001",
  "original_amount": "5000.00",
  "outstanding_amount": "5500.00",
  "currency": "BRL",
  "due_date": "2026-08-10"
}
```

A dívida deriva creditor_id do contrato e customer_id pelo relacionamento; nenhum
desses campos é aceito no body de Debt. Contrato e carteira devem pertencer ao mesmo
credor e tenant. Cadastro exige tenant/credor ativos e carteira ativa para Debt.
Inativação posterior preserva o histórico e a leitura administrativa autorizada.
Cadastrar contrato por Customer UUID não exige recalcular fingerprint nem chave CPF.

Valores JSON são **strings**, positivos, com até duas casas decimais e limite
`9999999999999999.99`; respostas usam duas casas, por exemplo `"5500.00"`. Saldo
pode superar o valor original. Números JSON, booleanos, expoentes, NaN, infinidades,
escala excessiva e overflow são rejeitados sem arredondamento. Domínio usa Decimal;
PostgreSQL usa numeric(18,2) e CHECKs com limites finitos. SQL privilegiado com escala
excessiva pode ser arredondado pelo PostgreSQL: a rejeição ocorre antes, na aplicação.
Moeda única BRL. Vencimento exige YYYY-MM-DD; datas passadas/futuras são válidas,
sem cálculo de juros ou de elegibilidade para negociação.

Listas usam paginação SQL, ordem created_at/id, offset >= 0, limit 1–100 (padrão 20).
Exemplo: `GET .../debts/?status=OPEN&due_date_from=2026-01-01&due_date_to=2026-12-31&limit=20`.
Customer é filtrado por Contract. Filtros desconhecidos, UUIDs inválidos e intervalos
invertidos retornam 400; referências ausentes/externas em filtros retornam página
vazia indistinguível. Referência técnica segue Portfolio e é única por tenant/credor.

Sessão e Membership ativa são obrigatórias; staff/superuser não têm bypass. POST
exige cookie de sessão e `X-CSRFToken`. Campos desconhecidos, IDs gerados, status,
versão e timestamps no body são rejeitados. Respostas e erros recebem
`Cache-Control: no-store, private` e `X-Correlation-ID`. Erros sanitizados: 400
payload/filtros, 403 acesso/CSRF, 404 recurso inexistente/externo, 409 duplicidade ou
incompatibilidade/inatividade de recursos autorizados, 503 auditoria ou integridade
inesperada. Não há PATCH, DELETE ou endpoint de histórico financeiro nesta entrega.

Debt + snapshot inicial + debt.create confirmam na mesma transação; qualquer falha
reverte tudo. Snapshot contém saldo/moeda/status/versão/ator/momento do cadastro;
auditoria genérica não contém valores nem referências. Contracts têm contract.create
obrigatório. FKs compostas PostgreSQL protegem vínculos mesmo por SQL direto; SQLite
não comprova integridade composta, concorrência ou precisão financeira equivalente.
Atualização de saldo/status/histórico será NEG-26; importação será NEG-24.

## Carteiras de cobrança — NEG-22

O módulo debts agora permite cadastrar Portfolio vinculada obrigatoriamente a um
Creditor do mesmo Tenant. Consulte a [ADR-011](docs/adr/ADR-011-collection-portfolios-and-composite-tenant-integrity.md)
e o [relatório da entrega](docs/NEG-22-entrega.md).

| Endpoint | Contrato |
| --- | --- |
| GET `/api/v1/tenants/{tenant_id}/portfolios/` | Filtros creditor_id/status; offset >= 0; limit 1–100, padrão 20; ordem created_at/id |
| POST `/api/v1/tenants/{tenant_id}/portfolios/` | `{"creditor_id":"<UUID>","external_reference":"portfolio-001","name":"Carteira de crédito pessoal"}`; 201, ACTIVE |
| GET `/api/v1/tenants/{tenant_id}/portfolios/{portfolio_id}/` | id, creditor_id, external_reference, name, status, created_at, updated_at; 200 |
| PATCH `/api/v1/tenants/{tenant_id}/portfolios/{portfolio_id}/` | `{"name":"Nova carteira","status":"INACTIVE"}`; ao menos um campo; 200 |

| Permissões | Manager | Operator |
| --- | --- | --- |
| portfolio:list / portfolio:read | Sim | Sim |
| portfolio:create / portfolio:update | Sim | Não |

User, Tenant e Membership precisam estar ativos; não há bypass staff/superuser.
Mutações exigem sessão e `X-CSRFToken` conforme autenticação abaixo. Respostas têm
`Cache-Control: no-store, private` e `X-Correlation-ID`. Campos desconhecidos,
identificadores e timestamps enviados para edição são rejeitados. Referência técnica
é imutável, ASCII, sem espaços internos, em minúsculas, com até 100 caracteres;
normalização remove espaços externos. Não use dados pessoais/financeiros na referência.
Nome preserva acentos, remove espaços externos e rejeita controles, com até 255 caracteres.

PostgreSQL garante UNIQUE `(tenant_id, creditor_id, external_reference)`; a mesma
referência pode existir em credores distintos. A FK composta física
`Portfolio(tenant_id, creditor_id) → Creditor(tenant_id, id)` impede vínculos cruzados
inclusive por SQL/ORM direto. FKs convencionais usam PROTECT, sem cascata. UNIQUE
`(tenant_id, creditor_id, id)` prepara o NEG-23. Migrations novas e reversíveis
preservam o baseline. SQLite não recebe a FK composta e não comprova essa proteção.

Criar/reativar exige credor ativo. Credor inativo permite leitura administrativa,
alteração de nome e inativação; seu histórico permanece. Inativar/reativar credor
não modifica carteiras em massa. Futuras dívidas/importações devem validar toda a
cadeia ativa. No-op preserva updated_at e não duplica auditoria. Mutação e evento
portfolio.create/update confirmam atomicamente sob a ordem de locks
Tenant → User → Membership → Creditor → Portfolio.

Erros sanitizados: 400 payload/filtros, 403 autorização/CSRF, 404 recurso ausente ou
externo indistinguível, 409 duplicidade/credor inativo, 503 auditoria/integridade
inesperada. Credor ausente/externo usado como filtro retorna página vazia.
Não há DELETE, transferência de credor/tenant, alteração da referência ou operações em massa.

```powershell
uv run pytest tests/unit/debts/test_portfolio.py
uv run pytest tests/integration/debts -k portfolio
uv run pytest --cov=src --cov-branch --cov-report=term-missing
uv run python manage.py spectacular --validate --fail-on-warn
```

Integração física e concorrência exigem PostgreSQL 17 e Redis 7.4 exclusivos de teste
via TEST_DATABASE_URL/TEST_REDIS_URL. Os testes de migration reversa usam banco
descartável sem Portfolio; não execute rollback destrutivo em produção com carteiras.
A configuração e a âncora criptográfica de CPF existentes permanecem preservadas.

## Consumidores — NEG-21

O módulo `debts` implementa Customer como identidade de negócio independente de
User/Membership. Persiste UUID, tenant, nome, fingerprint HMAC do CPF, versão e
timestamps UTC. Nenhum CPF original é persistido ou recuperável. Nome continua
sendo dado pessoal e fingerprint é pseudonimizado. Consulte
[ADR-010](docs/adr/ADR-010-customer-identity-and-tenant-scoped-cpf-protection.md) e
[relatório de entrega](docs/NEG-21-entrega.md).

Configure uma chave aleatória independente de `DJANGO_SECRET_KEY` e
`LOGIN_RATE_HMAC_KEY`, em Base64, com pelo menos 32 bytes. Para gerar localmente:

```powershell
uv run python -c "import secrets, base64; print(base64.b64encode(secrets.token_bytes(32)).decode('ascii'))"
```

Guarde somente no `.env` local ignorado pelo Git ou no gerenciador de segredos em
produção. Configure `CUSTOMER_CPF_HMAC_KEY=<chave gerada>` e
`CUSTOMER_CPF_HMAC_KEY_VERSION=v1`. Não copie a chave sintética dos testes. Produção
falha ao iniciar com configuração inválida. Local permite setup, mas cadastros
retornam 503 se a configuração estiver ausente, inválida ou não inicializada.

Produção também rejeita a chave pública dos testes, chaves com todos os bytes iguais
e reutilização de SECRET_KEY, LOGIN_RATE_HMAC_KEY ou senhas configuradas de SMTP,
PostgreSQL e Redis (comparando texto e material Base64 decodificado). Essas barreiras
detectam erros óbvios; não comprovam entropia. Gere a chave com fonte criptograficamente
segura e armazene-a em secret manager com acesso restrito.

Depois de aplicar migrations, inicialize explicitamente o registro de consistência:

```sh
uv run python manage.py migrate
uv run python manage.py initialize_customer_cpf_key
# Em Compose, com as variáveis configuradas antes de iniciar o container:
docker compose exec api python manage.py initialize_customer_cpf_key
```

Repetir o comando com a mesma chave/versão é seguro. Alteração incompatível é
bloqueada, inclusive entre workers; registro ausente com consumidores existentes
exige recuperação controlada. Nunca apague o registro para trocar a chave. Sem CPF
reversível, rotação exige reobtenção autorizada/reimportação e reconciliação dos
UUIDs existentes. A ADR descreve a futura migração; rotação e correção de CPF não
estão implementadas.

No deploy, depois de migrar e antes de liberar tráfego de cadastro, execute
`initialize_customer_cpf_key` com os mesmos secrets/versão usados pelos workers.
Um código de saída diferente de zero deve impedir a liberação do tráfego. O comando
verifica a âncora existente e nunca troca a chave para corrigir uma divergência.

| Endpoint | Contrato |
| --- | --- |
| GET `/api/v1/tenants/{tenant_id}/customers/` | offset >= 0, limit 1–100 (padrão 20), ordem created_at/id |
| POST `/api/v1/tenants/{tenant_id}/customers/` | `{"full_name":"Consumidor Exemplo","cpf":"00000000191"}`; 201 |
| GET `/api/v1/tenants/{tenant_id}/customers/{customer_id}/` | UUID, full_name, created_at, updated_at; 200 |
| PATCH `/api/v1/tenants/{tenant_id}/customers/{customer_id}/` | `{"full_name":"Outro Nome"}`; 200, sem evento/timestamp novo em no-op |

O CPF acima é uma fixture matemática sintética, sem afirmação de identidade civil.
Aceita onze dígitos ASCII ou pontuação convencional; CPF é write-only. Sessão e
`X-CSRFToken` são obrigatórios nas mutações, conforme o fluxo de autenticação abaixo.
Não há DELETE, consulta pública por CPF, filtros desconhecidos ou CPF em query string.
Respostas contêm `Cache-Control: no-store, private` e `X-Correlation-ID`.

| Permissão | Manager | Operator |
| --- | --- | --- |
| customer:list / customer:read | Sim | Sim |
| customer:create / customer:update | Sim | Não |

User/Membership/Tenant devem estar ativos; superuser sem vínculo recebe 403.
Erros usam `{"code":"...","detail":"..."}` sanitizado: payload/CPF/nome inválido
400, acesso/CSRF 403, UUID ausente ou externo 404 idêntico, duplicidade no tenant
409 (`conflict`), falha de auditoria 503 (`audit_unavailable`), configuração HMAC
503 (`customer_identity_unavailable`), falha de persistência 503. Mesmo CPF em tenants
distintos é permitido; identidade, tenant e timestamps não são editáveis pelo cliente.

Criação/alteração e auditoria confirmam juntas; falha obrigatória reverte a mutação.
Antes do piloto, definir retenção e revisar sanitização de logs, SQL, proxies, APM
e captura de payloads JSON. HMAC não estabelece conformidade integral com a LGPD.

```sh
uv run pytest tests/unit/debts
uv run pytest tests/integration/debts
uv run pytest --cov=src --cov-branch --cov-report=term-missing
```

Integração e concorrência exigem PostgreSQL 17 e Redis 7.4 exclusivos conforme as
variáveis `TEST_DATABASE_URL`/`TEST_REDIS_URL` documentadas abaixo. SQLite não é
evidência de locks. Os três jobs existentes do CI foram preservados; o smoke
inicializa e verifica a chave sintética duas vezes após as migrations.

## Persistência e readiness (NEG-13)

PostgreSQL é a fonte de verdade; Redis contém apenas dados temporários. Produção
exige DATABASE_URL PostgreSQL e REDIS_URL. Local permite SQLite e LocMem.

CACHE_TTL tem padrão 300 segundos. CACHE_KEY_PREFIX usa negocia-local,
negocia-test ou negocia-production. DATABASE_CONNECT_TIMEOUT,
REDIS_CONNECT_TIMEOUT e REDIS_SOCKET_TIMEOUT têm padrão 2 segundos;
DATABASE_STATEMENT_TIMEOUT_MS tem padrão 2000 milissegundos.

Testes usam TEST_DATABASE_URL e TEST_REDIS_URL, sem reutilizar as URLs normais.
Django cria um banco test_ separado; o CI usa Redis exclusivo no banco /15.
Sem essas variáveis os testes usam SQLite em memória e LocMem. Use somente
serviços exclusivos de teste. Nenhum teste executa flushdb.

GET /health/ready/ executa SELECT 1 e escreve, lê e remove uma chave temporária
de cache: retorna 200 com status ready ou 503 com status unavailable, sem
detalhes internos. GET /health/live/ independe das dependências. Ambos permitem
somente GET e são isentos de redirecionamento HTTPS para sondas HTTP.

Após docker compose up --build --wait, execute docker compose exec api python
manage.py migrate duas vezes e consulte /health/ready/. Pare redis e postgres
individualmente com docker compose stop: readiness deve retornar 503 e liveness
200. Restaure com docker compose start --wait e confirme readiness 200.
O CI valida migrações repetidas, interrupções reais e expiração do cache.
As menções abaixo a validações futuras do NEG-13 são substituídas por este fluxo.

Base de um monólito modular com Python 3.11.1, Django 5.2 LTS, DRF e drf-spectacular. Dependências e ferramentas de desenvolvimento são gerenciadas por `uv`, com versões exatas em `uv.lock`.

## Executar localmente

Instale o uv e o Python 3.11.1. No PowerShell, na raiz:

```powershell
uv sync --locked
Copy-Item .env.example .env
uv run python manage.py check
uv run python manage.py migrate
uv run python manage.py runserver
```

O `manage.py` adiciona `src` ao caminho de importação. Não é necessário ativar `.venv`. O ambiente local usa SQLite por padrão; `.env` é carregado somente em desenvolvimento local sem sobrescrever variáveis já presentes no processo. Nenhum segredo real deve ser versionado.

- `GET /health/live/`: `200 {"status": "ok"}`, sem acessar banco ou serviços externos.
- `/api/v1/schema/`: schema OpenAPI em desenvolvimento.
- `/api/v1/docs/`: Swagger UI em desenvolvimento (requer acesso à CDN para os assets).

```powershell
uv run pytest
uv run python manage.py makemigrations --check --dry-run
uv run python manage.py spectacular --validate --fail-on-warn --file schema.yml
```

### Qualidade e testes (NEG-15)

Os comandos abaixo funcionam no PowerShell e em bash/zsh:

```sh
uv sync --locked
uv run pytest tests/unit
uv run pytest tests/integration
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run pytest --cov=src --cov-branch
```

`tests/unit` contém verificações em Python puro, sem banco ou Redis; uma fixture
automática bloqueia conexões de rede e pytest-django bloqueia acesso ao banco sem
autorização explícita. O exemplo com `Decimal` demonstra apenas aritmética Python,
sem simular regras futuras do motor. Testes que inicializam Django, incluindo os
de configuração de produção, ficam em `tests/integration`. Os marcadores `unit`
e `integration` são registrados e atribuídos por diretório, permitindo também
`uv run pytest -m unit`. `tests/conftest.py` fornece fixtures compartilhadas;
as fixtures de infraestrutura estão no diretório de integração. Use somente dados
sintéticos: dados reais de consumidores nunca devem entrar em fixtures.

Sem variáveis de serviços, integração usa SQLite em memória e LocMemCache. Para
testar PostgreSQL/Redis como no CI, use serviços exclusivos de teste, nunca bancos
de produção. Configure uma URL de banco dedicada (o usuário precisa poder criar
o banco `test_...` do pytest-django) e um índice Redis reservado aos testes:

```powershell
# Windows / PowerShell; substitua as credenciais sintéticas pelas do ambiente de teste.
$env:TEST_DATABASE_URL = "postgresql://negocia:test-password@localhost:5432/negocia_ci"
$env:TEST_REDIS_URL = "redis://localhost:6379/15"
uv run pytest tests/integration
Remove-Item Env:TEST_DATABASE_URL, Env:TEST_REDIS_URL
```

```sh
# Linux / macOS; variáveis limitadas a este comando.
TEST_DATABASE_URL=postgresql://negocia:test-password@localhost:5432/negocia_ci \
TEST_REDIS_URL=redis://localhost:6379/15 uv run pytest tests/integration
```

O Compose de desenvolvimento não publica as portas desses serviços no host;
para os comandos acima, forneça instâncias de teste acessíveis nessas URLs.
Os testes verificam liveness sem dependências, readiness com serviços disponíveis,
expiração de cache e falhas simuladas de infraestrutura, sem mocks de regras de
negócio. PostgreSQL usa banco temporário separado e os probes de cache usam chaves
únicas com limpeza. O CI executa integração com PostgreSQL e Redis do próprio job.

Ruff usa Python 3.11, linhas de 100 colunas, imports ordenados (`I`), erros Python
(`E`/`F`), convenções de nomes (`N`), práticas de linguagem (`UP`), erros comuns
(`B`) e verificações adicionais (`RUF`). Use `uv run ruff check . --fix` e
`uv run ruff format .` para correções automáticas e revise o diff. A exceção `F405`
é limitada aos settings compostos por imports Django; migrações permitem atributos
mutáveis de classe gerados pelo Django (`RUF012`).

Mypy usa django-stubs com os settings de teste. Domínio e aplicação, quando
criados sob `modules/*/domain` e `modules/*/application`, exigem funções tipadas,
chamadas tipadas e parâmetros de genéricos explícitos. A integração com Django/ORM
é incremental: funções sem anotações ainda são permitidas fora dessas camadas,
mas seus corpos são analisados. Somente `environ`, sem stubs, tem imports não
tipados permitidos explicitamente. Novas exceções devem ter escopo específico.

A cobertura exibe linhas e branches por arquivo/módulo, incluindo linhas ausentes;
migrações geradas são excluídas. Para HTML use
`uv run pytest --cov=src --cov-branch --cov-report=html` (saída em `htmlcov/`).
O CI também gera `coverage.xml`. Ainda não há meta mínima nesta sprint: a meta
por módulo financeiro será definida quando suas regras forem implementadas.
Os testes de produção executados em subprocessos não entram no relatório atual.

## Verificações antes do commit

Com Git, uv e Python 3.11.1 disponíveis no PATH, execute na raiz do clone.
Os comandos são os mesmos no Windows (PowerShell), Linux e macOS (bash/zsh),
sem precisar ativar o ambiente virtual:

```sh
uv sync --locked
uv run pre-commit install
uv run pre-commit run --all-files
```

Instale o hook em cada novo clone. A instalação inicial dos hooks pode baixar
dependências; as verificações normais não precisam de PostgreSQL, Redis ou Docker.
O Ruff usa o ambiente e o lockfile do projeto, via `uv run --locked`, e lê a
configuração do repositório. Os demais hooks têm versão fixada no arquivo
`.pre-commit-config.yaml`.

Ao executar `git commit`, os hooks verificam os arquivos preparados no staging:
lint e formatação Python, sintaxe YAML/TOML, espaços ao final das linhas, newline
final, marcadores de conflito e padrões de chaves privadas. A detecção de chaves
privadas não substitui a revisão de outros segredos, como senhas e tokens.
Lint ou YAML inválido bloqueiam o commit e precisam ser corrigidos.

Se um hook modificar arquivos, o commit é interrompido. Revise as mudanças com
`git diff`, adicione novamente somente os arquivos revisados com `git add caminho`
e tente o commit outra vez. Para executar manualmente apenas nos arquivos staged:

```sh
uv run pre-commit run
```

Os hooks não executam pytest nem mypy. O CI continua obrigatório e independente
da instalação local: ignorar os hooks não dispensa as verificações do CI.

## Desenvolvimento com Docker Compose

Requer Docker Engine/Docker Desktop em execução e Docker Compose v2. O Compose é
exclusivo de desenvolvimento: monta `src` e `manage.py` e usa o reload do Django.
A imagem instala Python 3.11.1 e dependências de runtime do `uv.lock` com
`uv sync --locked`; a aplicação executa como usuário `app` (UID 10001).

No PowerShell, na raiz do repositório:

```powershell
Copy-Item .env.example .env
# Edite .env e substitua POSTGRES_PASSWORD por uma senha local.
docker compose config --quiet
docker compose build
docker compose up --build --wait --wait-timeout 120
docker compose ps
curl.exe --fail http://localhost:8000/health/live/
docker compose logs -f api postgres redis
```

Não sobrescreva um `.env` existente ao copiar o exemplo. `POSTGRES_PASSWORD` é
obrigatória (ausente ou vazia impede a configuração); o valor do exemplo é
apenas um placeholder, sem credencial real. Use letras, números, hífen e
underscore para que a senha possa compor a URL de conexão sem codificação.
`POSTGRES_USER` e `POSTGRES_DB` são opcionais, com padrão `negocia`.
`API_PORT` é opcional, com padrão `8000`; se alterada, ajuste a URL do curl.
O arquivo `.env` é ignorado pelo Git e excluído do contexto de build.

O Compose define `DATABASE_URL` com host `postgres` e `REDIS_URL` com host
`redis`, sobrepondo o SQLite do exemplo para a API. PostgreSQL 17 e Redis 7.4
ficam acessíveis pela rede do Compose, sem publicar portas no host. A API
publica somente em `127.0.0.1`. Ela inicia após os healthchecks `pg_isready`
e `redis-cli ping`; seu próprio healthcheck usa `/health/live/`, que não
valida dependências. Readiness e validação de migrações ficam em NEG-13;
nenhuma migração roda automaticamente ao iniciar.

Para reconstruir após mudar dependências ou o Dockerfile, reiniciar e parar:

```powershell
docker compose up --build --wait --wait-timeout 120
docker compose restart
docker compose stop
docker compose start
docker compose down
```

Alterações em `src` recarregam automaticamente. Para adicionar dependências,
use `uv add pacote`, versione `pyproject.toml` e `uv.lock` e reconstrua a imagem.
As ferramentas de teste continuam disponíveis no ambiente `uv` do host.

`--wait` mantém os serviços em segundo plano e aguarda todos ficarem saudáveis
antes de retornar, evitando executar o curl durante a inicialização da API.
Os mounts de código são somente leitura; gere arquivos de migração pelo host
com `uv run python manage.py makemigrations`, usando o ambiente local descrito
acima (SQLite por padrão). A aplicação das migrações e sua validação com
PostgreSQL ficam em NEG-13.

O job **Docker Smoke Test** do CI valida o Compose, constrói e inicia os serviços,
verifica liveness, usuário não root e conexões com PostgreSQL e Redis. A
persistência foi verificada localmente reiniciando os containers e conferindo
um registro de teste no PostgreSQL; esse teste não executa migrações.

O volume nomeado `postgres_data` preserva o banco entre reinícios e
`docker compose down`/`up`. As variáveis de usuário, senha e banco inicializam
apenas um volume novo; alterá-las em `.env` não modifica um banco já criado.
Para limpar completamente o ambiente de desenvolvimento:

```powershell
docker compose down --volumes --remove-orphans
```

**Atenção: remover volumes apaga os dados do PostgreSQL permanentemente.**
Redis é um cache descartável e não tem volume persistente.

## Estrutura e limites

```text
manage.py
src/
  config/
    settings/{base,local,test,production}.py
    urls.py, wsgi.py, asgi.py
  modules/
    identity/infrastructure/django/  # User, AppConfig e migração inicial
tests/
  unit/
  integration/
docs/adr/
```

Cada contexto cresce apenas quando houver comportamento. `domain` conterá Python puro e regras de negócio, sem Django, DRF, ORM ou adaptadores. `application` orquestrará casos de uso e declarará portas, dependendo apenas do domínio. `infrastructure` implementará essas portas e a persistência. `interfaces` exporá HTTP e fará a tradução de entrada e saída. A composição das implementações concretas pertence à borda da aplicação, nunca ao domínio ou aos casos de uso. O teste de arquitetura verifica imports estáticos das camadas existentes; incluindo domínio e aplicação de tenancy.

Contextos previstos: `identity` (identidade), `tenancy` (organizações e isolamento), `debts` (dívidas), `policies` (políticas), `negotiation` (negociação e pricing), `agreements` (acordos), `payments` (pagamentos) e `channels` (canais). Os contextos se comunicam por contratos explícitos; não devem acessar ORM ou detalhes internos de outro módulo. `identity` contém o User customizado e Membership; `tenancy` implementa empresas contratantes e credores. User herda AbstractUser e mantém a identidade global. Autenticação por sessão e RBAC por tenant estão implementados no NEG-18, descrito abaixo. Nenhuma regra de negociação foi implementada.

## Ambientes e produção

`config.settings.local` é o padrão de `manage.py`; testes usam `config.settings.test`. WSGI e ASGI usam produção por padrão. Para servidores, configure o caminho de importação e selecione explicitamente o ambiente:

```powershell
$env:PYTHONPATH = "src"
$env:DJANGO_SETTINGS_MODULE = "config.settings.production"
```

Produção e testes não carregam `.env`; em produção, as configurações devem vir do ambiente do processo.

Injete `DJANGO_SECRET_KEY` forte (mínimo 50 caracteres), `DJANGO_ALLOWED_HOSTS` com hosts explícitos e `DATABASE_URL` PostgreSQL. A inicialização falha explicitamente se faltarem. `DEBUG` fica sempre desativado em produção, mesmo se a variável pedir o contrário. HTTPS, cookies seguros e HSTS são exigidos (liveness é isento do redirecionamento HTTPS para permitir sondas HTTP); termine TLS na infraestrutura e configure encaminhamento seguro conforme o ambiente. A validação da conexão e implantação PostgreSQL será feita em NEG-13.

A documentação não tem rotas em produção por padrão. Se `DJANGO_API_DOCS_ENABLED=True`, schema e Swagger exigem sessão autenticada de usuário staff. O login de negócio está disponível em `/api/v1/auth/login/`. Endpoints de credores exigem sessão e Membership ativa com RBAC por tenant. Liveness é público e independente de autenticação. `DJANGO_CSRF_TRUSTED_ORIGINS` recebe origens HTTPS separadas por vírgula quando necessário.

Persistência e relógio do Django usam UTC (`USE_TZ=True`). Datas comerciais serão convertidas explicitamente com `zoneinfo.ZoneInfo("America/Sao_Paulo")` na fronteira apropriada; não tratar datas locais ingênuas como instantes UTC.

## Dependências e decisões

Versione `pyproject.toml`, `uv.lock` e `.python-version`. Para instalar sem alterar o lockfile use `uv sync --locked`. Para adicionar dependências use `uv add pacote` (ou `uv add --dev pacote`). `requirements.txt` é apenas exportação de compatibilidade:

```powershell
uv export --no-dev --format requirements-txt --no-hashes --output-file requirements.txt
```

Decisões: [ADR-001](docs/adr/ADR-001-monolito-modular.md), [ADR-002](docs/adr/ADR-002-arquitetura-hexagonal.md), [ADR-003](docs/adr/ADR-003-persistencia.md), [ADR-004](docs/adr/ADR-004-api-versionada.md).


## Tenants e credores (NEG-16)

O módulo `src/modules/tenancy` separa entidades Python, casos de uso, ports e
adapters Django. Tenant representa a empresa contratante; Creditor pertence a
um único tenant. Ambos têm UUID e datas UTC. Tenant inicia ACTIVE e pode ser
SUSPENDED; Creditor inicia ACTIVE e pode ser INACTIVE. Suspensão preserva dados,
bloqueia cadastro e alterações operacionais de credores. Leitura de suspensos
é exclusiva do caminho administrativo descrito no NEG-17 abaixo.
Não há exclusão nos casos de uso. APIs autenticadas de credores foram adicionadas no NEG-18.

O slug é globalmente único e imutável. A referência externa é única por tenant:
normalização `strip().casefold()`, ASCII, primeiro caractere alfanumérico e demais
alfanuméricos, ponto, underscore ou hífen, até 100 caracteres. Slugs recebem
`strip().lower()` e aceitam grupos alfanuméricos separados por hífen simples.
As entidades validam nomes não vazios de até 255 caracteres. Os ports exigem
`TenantContext` explícito em todas as operações de credores (NEG-17). Constraints protegem unicidade,
FK e status; locks de tenant coordenam suspensão e operações de credores.
Consulte [ADR-005](docs/adr/ADR-005-shared-database-multi-tenancy.md).

Aplique as migrations antes dos comandos:

```sh
uv run python manage.py migrate
uv run python manage.py create_tenant --name "Assessoria Alfa" --slug assessoria-alfa
uv run python manage.py create_creditor --tenant-slug assessoria-alfa --external-reference banco-a --legal-name "Banco A S.A." --display-name "Banco A"
uv run python manage.py list_creditors --tenant-slug assessoria-alfa --status ACTIVE
uv run python manage.py change_creditor_status --tenant-slug assessoria-alfa --creditor-id <UUID> --status INACTIVE
uv run python manage.py change_tenant_status --tenant-slug assessoria-alfa --status SUSPENDED
uv run python manage.py change_tenant_status --tenant-slug assessoria-alfa --status ACTIVE
```

Os quatro comandos de mutação aceitam `--actor-ref operator-001`. Esse valor é
uma referência operacional declarada: os eventos registram `actor_ref` e
`actor_verified=false`, sem atribuir autenticação ou permissões. Sem o argumento,
`actor_ref` é null. Use um identificador técnico de 1 a 100 caracteres ASCII
(letras, números, ponto, underscore, dois-pontos ou hífen; primeiro alfanumérico),
sem dados pessoais, tokens ou credenciais. A referência vale somente durante o
comando e é preservada nos eventos adiados até o commit e nas rejeições.

Substitua `<UUID>` pelo ID exibido no cadastro/listagem. Em Docker Compose:

```sh
docker compose up --build --wait
docker compose exec api python manage.py migrate
docker compose exec api python manage.py migrate
docker compose exec api python manage.py check
docker compose exec api python manage.py create_tenant --name "Assessoria Beta" --slug assessoria-beta
docker compose exec api python manage.py list_creditors --tenant-slug assessoria-beta
```

Todos os cinco comandos também funcionam trocando o prefixo `uv run python` por
`docker compose exec api python`. Erros esperados viram CommandError (saída 1);
sucesso retorna 0. A CLI exige acesso operacional autorizado ao ambiente:
`--tenant-slug` é escopo de dados, não identidade autenticada. Não existe ator
verificado na CLI atual; `--actor-ref` é apenas declarado. Eventos estruturados
JSON vão para `negocia.tenancy`;
o logger já emite em INFO no console. Sucessos são emitidos apenas após commit;
configure coleta e retenção no ambiente. Não há tabela de auditoria, payloads de
entrada ou credenciais nos eventos.

```sh
uv run pytest tests/unit/tenancy
uv run pytest tests/integration/tenancy
uv run pytest --cov=src --cov-branch
```

Configure `TEST_DATABASE_URL` e `TEST_REDIS_URL` com serviços exclusivos conforme
as instruções de testes acima. Testes unitários usam mocks dos ports sem rede ou
banco. Integração cobre ORM, constraints, rollback, isolamento e comandos.
Os cenários concorrentes são executados somente com PostgreSQL real;
SQLite os marca como skipped. Eles usam conexões independentes, barreiras e
observação explícita de locks PostgreSQL. O job Backend Validation já fornece
PostgreSQL 17 e Redis 7.4; quality permanece sem serviços e Docker Smoke Test
aplica também a nova migration. Não foi modificada a migration do User.

## Isolamento por contexto explícito (NEG-17)

`TenantContext` é imutável e contém um UUID de tenant e `actor_id: int | None`.
Não contém papel/permissões e não comprova autenticação ou autorização. Ausência,
UUID cru, string ou contexto estruturalmente inválido são rejeitados antes de
consultas. Nenhum tenant padrão ou contexto implícito é escolhido.

Exemplo interno de composição, executado em `uv run python manage.py shell`
após criar um tenant pelos comandos acima (substitua o UUID):

```python
from modules.tenancy.application.resolve_operational_context import ResolveOperationalContext
from modules.tenancy.application.use_cases.create_creditor import CreateCreditor
from modules.tenancy.application.use_cases.list_creditors import ListCreditors
from modules.tenancy.infrastructure.repositories.django_creditor_repository import (
    DjangoCreditorRepository,
)
from modules.tenancy.infrastructure.repositories.django_tenant_repository import (
    DjangoTenantRepository,
)

tenants = DjangoTenantRepository()
creditors = DjangoCreditorRepository()
context = ResolveOperationalContext(tenants).execute("<UUID do tenant>")
created = CreateCreditor(tenants, creditors).execute(context, "banco-a", "Banco A")
assert created.tenant_id == context.tenant_id
rows = ListCreditors(tenants, creditors).execute(context)
found = creditors.get_by_id(context, created.id)
same = creditors.get_by_external_reference(context, "BANCO-A")
```

O resolver operacional valida formato antes de consultar, existência e status
ACTIVE. É restrito a código interno/CLI autorizado pelo ambiente e sempre emite
actor_id=None. Os casos de uso e repositories revalidam existência/status;
contexto antigo não autoriza escrita em tenant suspenso. As escritas preservam
transação, lock do tenant, constraints e eventos após commit. Todas as consultas
ORM normais passam pelo helper interno `creditor_scope(context)`; os ports não
expõem QuerySets nem operações genéricas sem escopo. Um credor externo produz o
mesmo `CreditorNotFoundError` de um credor inexistente. Criação rejeita divergência
entre entidade e contexto antes de persistir e não há operação para mover tenant.

Os comandos existentes mantêm os mesmos argumentos e saída. Criação e alteração
de credores resolvem contexto ACTIVE. `list_creditors` é explicitamente uma
listagem administrativa: usa `ListCreditorsForAdministration` e um port separado,
somente de leitura, para preservar inspeção de tenants suspensos. Exemplo:

```sh
uv run python manage.py change_tenant_status --tenant-slug assessoria-alfa --status SUSPENDED
uv run python manage.py list_creditors --tenant-slug assessoria-alfa --status ACTIVE
```

Essa leitura permanece limitada ao tenant selecionado. `ListCreditors` normal
rejeita suspensão; não existe parâmetro de bypass. Todos os comandos dependem de
acesso operacional ao ambiente, sem inferir permissões Django ou Membership.

```sh
uv run pytest tests/unit/tenancy tests/unit/test_architecture.py
uv run pytest tests/integration/tenancy/test_tenant_isolation.py
uv run pytest tests/integration/tenancy/test_concurrency.py
```

Use TEST_DATABASE_URL e TEST_REDIS_URL de serviços exclusivos de teste para
integração real. A matriz cobre listagens A/B, acesso por UUID, referências iguais
em tenants distintos, escritas externas, entidades divergentes, contextos
inválidos sem consultas, tenants inexistentes/suspensos, dados intactos após
rejeição e alternância/concorrência de contextos. O CI Backend Validation usa
PostgreSQL 17 e Redis 7.4 e executa também os testes de concorrência; a execução
SQLite local os ignora. Não foram criadas migrations nesta entrega.

O NEG-18 autentica, verifica tenant/Membership ativa e autoriza a ação
antes de construir o contexto com a PK do usuário. URLs e headers são apenas
seletores; o resolver operacional não deve ser ligado a HTTP. O contrato futuro
prevê 403 sem revelar tenants não autorizados e 404 idêntico para recurso ausente
ou de outro tenant após autorização. Consulte os endpoints do NEG-18 abaixo.

ORM direto e SQL bruto continuam privilegiados e podem contornar os ports;
sem RLS não existe garantia absoluta contra código que ignore esses contratos.
Relacionamentos futuros devem ser resolvidos pelo mesmo contexto e avaliar
integridade composta no banco. Workers deverão receber e revalidar tenant_id
explicitamente. Cache futuro usará
`negocia:{environment}:{tenant_id}:{resource}:{identifier}`, sem substituir a
fonte de verdade de permissões. Consulte o
[ADR-006](docs/adr/ADR-006-contexto-explicito-de-tenant.md) para os contratos e riscos.

## Autenticação e permissões (NEG-18)

Identidade é global: User preserva username e PK originais. Membership possui UUID,
user_id, tenant_id, role, status e datas UTC. Um usuário pode ser Manager em A e
Operator em B. As constraints garantem vínculo único por tenant/usuário e valores
válidos; vínculos usam FKs PROTECT. Não há CRUD público de usuários/Memberships.

As APIs usam SessionAuthentication e sessões PostgreSQL. Cookies de sessão são
HttpOnly e SameSite=Lax, com Secure em produção, prazo padrão de oito horas.
Login rotaciona chave de sessão e CSRF; logout invalida a sessão. O frontend deve
usar a mesma origem da API/reverse proxy, enviar cookies e X-CSRFToken e buscar
novo token após login. Não foi habilitado CORS com credenciais. Em JavaScript,
use `credentials: "same-origin"`; o token mascarado vem do endpoint CSRF, sem
precisar ler o cookie de sessão. SameSite não substitui a validação CSRF.

A sessão é vinculada à instância e às credenciais efetivamente verificadas pelo
Django. Troca de senha detectada antes de criar a sessão rejeita o login; uma
troca posterior invalida a sessão no próximo acesso. O teste de logout verifica
a remoção e a impossibilidade de reutilizar a chave vigente após o último login.

### Configuração

| Variável | Padrão | Uso |
|---|---|---|
| SESSION_COOKIE_AGE | 28800 | Expiração da sessão, em segundos |
| LOGIN_ACCOUNT_LIMIT | 5 | Tentativas por identificador em cada janela |
| LOGIN_ORIGIN_LIMIT | 30 | Tentativas por REMOTE_ADDR em cada janela |
| LOGIN_WINDOW_SECONDS | 300 | Janela fixa a partir da primeira tentativa |
| LOGIN_RATE_HMAC_KEY | derivado de SECRET_KEY | Segredo opcional independente para HMAC-SHA256 |
| REDIS_URL | sem padrão | Redis compartilhado para login local/produção |
| TEST_REDIS_URL | sem padrão | Redis exclusivo dos testes; nunca usa REDIS_URL |

Duração e limites devem ser positivos. `.env` é lido apenas localmente. Configure
REDIS_URL também para autenticação local: sem Redis, login retorna 503, mesmo que
o cache local use LocMem. Produção continua exigindo PostgreSQL, Redis, segredo
forte, HTTPS e hosts explícitos. Cookies Secure e as restrições de schema/Swagger
foram preservados. DJANGO_CSRF_TRUSTED_ORIGINS aceita origens HTTPS explicitamente
confiáveis, sem habilitar confiança em headers de encaminhamento.

Rate limiting usa Lua atômico, TTL e duas cotas independentes. Todo login com
payload e CSRF válidos consome as duas cotas, incluindo sucesso e tentativa
limitada; novas tentativas não estendem a janela. Chaves contêm apenas HMAC do
identificador normalizado (`strip/casefold`) e da origem, com separação por tipo
e ambiente. Senha/username/IP brutos não são gravados no Redis ou nos eventos.
REMOTE_ADDR é a única origem aceita; X-Forwarded-For é ignorado. Atrás de proxy,
clientes compartilham a cota do proxy: dimensione-a e restrinja acesso direto à
API. Não há suporte implícito a proxies confiáveis. O limite por conta pode ser
abusado para indisponibilidade temporária; use janelas curtas e configuráveis.

### Provisionar o primeiro Manager

Exige acesso operacional autorizado ao ambiente. Crie uma conta comum pelo shell
Django, com senha interativa e os validadores existentes; a senha não entra na
linha de comando. Execute `uv run python manage.py shell` e use dados sintéticos
como referência, substituindo o username:

```python
from getpass import getpass

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password

User = get_user_model()
user = User(username="manager.alfa")
password = getpass("Senha: ")
validate_password(password, user)
user.set_password(password)
user.save()
del password
```

`createsuperuser`/`changepassword` também mantêm os mecanismos seguros Django,
mas não conferem acesso automático a tenants. O bootstrap aceita apenas conta
existente e ativa; nunca altera senhas, promove Operator ou reativa Membership.

```sh
uv run python manage.py bootstrap_tenant_manager --tenant-slug assessoria-alfa --username manager.alfa --actor-ref operator-001
```

Tenant deve existir e estar ativo. Primeiro vínculo é MANAGER/ACTIVE. Repetir
para o mesmo Manager ativo é idempotente; outro Manager ativo impede um novo
bootstrap. Operator ou vínculo inativo gera erro. O comando é transacional e
serializa concorrência pelo tenant. actor_ref é referência declarada, não ator
autenticado. Gestão posterior de vínculos pertence ao NEG-19.

### Endpoints e RBAC

| Método e rota | Requisito |
|---|---|
| GET /api/v1/auth/csrf/ | Anônimo; token mascarado + cookie, resposta sem cache |
| POST /api/v1/auth/login/ | CSRF válido, credenciais Django e cotas Redis |
| POST /api/v1/auth/logout/ | Sessão + CSRF; retorna 204 |
| GET /api/v1/auth/me/ | Sessão; somente identidade própria e vínculos/tenants ativos |
| GET /api/v1/tenants/{tenant_id}/creditors/ | Manager ou Operator |
| POST /api/v1/tenants/{tenant_id}/creditors/ | Manager + CSRF; retorna 201 |
| GET /api/v1/tenants/{tenant_id}/creditors/{creditor_id}/ | Manager ou Operator |
| PATCH /api/v1/tenants/{tenant_id}/creditors/{creditor_id}/ | Manager + CSRF; retorna 200 |

| Permissão | MANAGER | OPERATOR |
|---|---|---|
| creditor:list / creditor:read | Sim | Sim |
| creditor:create / creditor:update | Sim | Não |
| membership:list / membership:manage / audit:read | Sim | Não |

As permissões de Membership/auditoria apenas estabelecem a matriz, sem endpoints
nesta entrega. Papéis e ações desconhecidos são negados. Usuário sem vínculos
pode consultar `/auth/me/` com lista vazia, mas não acessar recursos de negócio.
is_superuser/is_staff e role em body/header nunca substituem Membership.

Listagem aceita `status=ACTIVE|INACTIVE`, `offset` não negativo e `limit` entre
1 e 100 (padrão 20). Retorna `{count, offset, limit, results}`, ordenado por
external_reference/id, com paginação no banco. POST aceita external_reference,
legal_name e display_name opcional; status inicial é ACTIVE. PATCH aceita somente
legal_name, display_name e status. Campos desconhecidos/imutáveis são rejeitados.
Atualização inválida não persiste nenhum campo; atualização equivalente preserva
updated_at. DELETE não está disponível.

### Exemplo de cliente com curl

Exemplo para Bash/Git Bash, com credenciais exclusivamente sintéticas. Em
PowerShell use `curl.exe` e adapte a sintaxe de variáveis. O cookie jar contém
a sessão; remova-o ao terminar e não o versione.

```sh
BASE=http://localhost:8000
CSRF=$(curl -sS -c cookies.txt "$BASE/api/v1/auth/csrf/" | uv run python -c 'import json,sys; print(json.load(sys.stdin)["csrf_token"])')
curl -sS -b cookies.txt -c cookies.txt -H "X-CSRFToken: $CSRF" -H 'Content-Type: application/json' --data '{"username":"manager.alfa","password":"example-password"}' "$BASE/api/v1/auth/login/"
# Login rotaciona o CSRF: obtenha um novo token usando a sessão estabelecida.
CSRF=$(curl -sS -b cookies.txt -c cookies.txt "$BASE/api/v1/auth/csrf/" | uv run python -c 'import json,sys; print(json.load(sys.stdin)["csrf_token"])')
curl -sS -b cookies.txt "$BASE/api/v1/auth/me/"
TENANT_ID='<UUID autorizado retornado em me>'
curl -sS -b cookies.txt "$BASE/api/v1/tenants/$TENANT_ID/creditors/?limit=20&offset=0"
curl -sS -b cookies.txt -H "X-CSRFToken: $CSRF" -H 'Content-Type: application/json' --data '{"external_reference":"banco-a","legal_name":"Banco A S.A."}' "$BASE/api/v1/tenants/$TENANT_ID/creditors/"
curl -sS -b cookies.txt -H "X-CSRFToken: $CSRF" -X POST "$BASE/api/v1/auth/logout/"
rm cookies.txt
```

### Erros, revogação e verificações

O formato é `{ "code": "permission_denied", "detail": "Permission denied." }`.
Payload inválido: 400; credenciais incorretas/inexistentes/inativas: 403 genérico;
sessão ausente, CSRF, ausência de vínculo, suspensão ou role insuficiente: 403;
credor externo/inexistente: 404 equivalente; referência duplicada: 409; cota:
429 + Retry-After em segundos; Redis indisponível no login: 503. Falhas de acesso
ao tenant não permitem distinguir tenant inexistente, suspenso ou não autorizado.

Cada requisição reconsulta User, Membership e Tenant. Escritas fazem uma checagem
preliminar para rejeitar chamadas não autorizadas sem adquirir locks. A decisão
definitiva permanece na revalidação dentro da transação, com locks na ordem
Tenant → User → Membership → recurso. A autorização é revalidada sob esses locks
antes de executar o caso de uso; os locks permanecem até commit/rollback.
Revogações futuras do NEG-19 devem
seguir essa ordem. Leituras já iniciadas podem terminar durante uma revogação.
Eventos de sucesso de mutações usam on_commit; logs são provisórios, sem tabela
AuditEvent. NEG-20 poderá persistir os pontos de emissão existentes.

```sh
uv run pytest tests/unit
uv run pytest tests/integration
uv run pytest --cov=src --cov-branch
uv run python manage.py check
uv run python manage.py makemigrations --check --dry-run
uv run python manage.py spectacular --validate --fail-on-warn
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run pre-commit run --all-files
```

Integração exige TEST_DATABASE_URL e TEST_REDIS_URL exclusivos, conforme a seção
de testes. Autenticação usa cookies reais com enforce_csrf_checks; concorrência
usa conexões PostgreSQL independentes e observação de locks. Redis testa cotas,
TTL, concorrência, origem forjada e indisponibilidade. Sem serviços, esses
cenários são explicitamente ignorados; SQLite não comprova locks PostgreSQL.
Não foram reduzidos os checks existentes ou alterados os três jobs de CI.

Detalhes: [ADR-007](docs/adr/ADR-007-session-authentication-and-tenant-rbac.md) e
[entrega NEG-18](docs/NEG-18-entrega.md). Sessões requerem banco disponível;
Redis indisponível bloqueia novos logins, sem invalidar sessões existentes.
Sem RLS, acesso privilegiado ORM/SQL ainda pode ignorar contratos de isolamento.


## NEG-20 ? Auditoria persistente

O m?dulo `modules.audit` mant?m a trilha de seguran?a/administra??o no PostgreSQL.
Eventos imut?veis incluem identidade verificada ou refer?ncia CLI declarada, tenant
autorizado, a??o, resultado, motivo t?cnico, alvo e correla??o. Login/logout s?o globais;
nega??es sem contexto comprovado tamb?m s?o globais. N?o h? consulta HTTP global.

Sucesso administrativo e auditoria s?o gravados na mesma transa??o. Falha obrigat?ria
reverte a altera??o e retorna 503 (`audit_unavailable`). Login salva sess?o e evento
juntos e publica o cookie ap?s commit. Logout continua revogando a sess?o se a auditoria
falhar. Altera??es idempotentes sem mudan?a n?o criam outro evento de altera??o.
`X-Correlation-ID` ? gerado pelo servidor em cada resposta; o header do cliente ? ignorado.
Comandos existentes (`create_tenant`, `change_tenant_status`, `create_creditor`,
`change_creditor_status`, `bootstrap_tenant_manager`) tamb?m possuem correla??o.
`--actor-ref operator-001` ? apenas uma refer?ncia t?cnica n?o verificada, sem dados pessoais.

Exemplo sint?tico de evento (campos selecionados):

```json
{"action":"creditor.create","outcome":"SUCCESS","actor_id":42,"actor_verified":true,"reason_code":null}
```

Ap?s autenticar pela sess?o existente, um Manager ativo pode consultar:

```bash
curl --cookie cookies.txt   'http://localhost:8000/api/v1/tenants/00000000-0000-0000-0000-000000000001/audit-events/?action=creditor.create&outcome=SUCCESS&limit=20&offset=0'
```

Filtros: `action`, `outcome`, `occurred_from`, `occurred_to` (ISO 8601 com timezone,
inclusive). Intervalos invertidos/campos desconhecidos retornam 400. `limit`: 1?100,
padr?o 20; `offset`: >=0, padr?o 0. Resposta: `count`, `limit`, `offset`, `results`.
Ordem: `occurred_at DESC, id DESC`. Somente eventos do tenant autorizado; respostas
omitem `actor_ref` e metadata. Operator e superuser sem Membership recebem 403.
PATCH/PUT/DELETE n?o s?o suportados. Sucessos e erros da consulta incluem pol?tica
`private, no-store, no-cache, must-revalidate, max-age=0` contra cache. Schema/Swagger
preservam as restri??es de produ??o. Falhas de neg?cio e de escopo ap?s autoriza??o
conservam o tenant validado, sem identificar recursos externos; a URL sozinha
n?o estabelece esse contexto.

Metadata aceita apenas `source` com enum `HTTP`, `CLI`, `INTERNAL`; os adapters
existentes usam `INTERNAL`. Senhas, cookies, tokens, CPF e strings livres n?o s?o aceitos.
N?o h? novas configura??es obrigat?rias ou servi?o adicional. Aplicar `uv run python
manage.py migrate` antes de servir a vers?o. Indisponibilidade ? registrada pelo logger
`negocia.audit` com c?digo controlado e correla??o, sem detalhes brutos da exce??o.

Testes (usar PostgreSQL/Redis exclusivos de teste nas vari?veis j? existentes):

```bash
uv run pytest tests/unit/audit
uv run pytest tests/integration/audit
uv run pytest --cov=src --cov-branch
```

Append-only descreve os fluxos normais da aplica??o; administradores do banco ainda
podem alterar dados. Recomenda-se separar credenciais de migration e restringir o role
runtime a SELECT/INSERT na tabela de auditoria. Reten??o, acesso a backups, investiga??o
e descarte exigem pol?tica aprovada; n?o h? purge autom?tico nem garantia WORM/LGPD.
Detalhes, cat?logo, limita??es e integra??o NEG-19: [ADR-008](docs/adr/ADR-008-persistent-security-and-administrative-audit-trail.md).


## Gerenciamento de usuários e convites (NEG-19)

User é uma identidade global; role/status pertencem à Membership de cada tenant.
Apenas Managers ativos de tenants ativos podem administrar esses vínculos. Não há
CRUD global, exclusão física nem alteração de email/senha de terceiros. Operadores,
staff e superusuários sem vínculo autorizado recebem 403.

| Método e rota | Permissão e comportamento |
| --- | --- |
| GET `/api/v1/tenants/{tenant_id}/memberships/` | `membership:list`; count/offset/limit/results; filtros role/status |
| GET `/api/v1/tenants/{tenant_id}/memberships/{id}/` | `membership:list`; ausente ou externo: 404 |
| PATCH `/api/v1/tenants/{tenant_id}/memberships/{id}/` | `membership:manage`; somente role/status; último Manager: 409 |
| POST `/api/v1/tenants/{tenant_id}/invitations/` | `membership:manage`; email/role; resposta genérica 202 |
| POST `/api/v1/auth/invitations/accept/` | CSRF obrigatório, inclusive anônimo; sucesso: 201; sem login automático |

Listagem: `?role=OPERATOR&status=ACTIVE&offset=0&limit=20`. Limite máximo 100;
ordenação por created_at/id. Campos e filtros desconhecidos são rejeitados. Respostas
não incluem email completo, senha, sessão, token, digest ou outros vínculos globais.

### Configuração e entrega

Use as variáveis de `.env.example`: `INVITATION_TTL_SECONDS` (86400),
`INVITATION_ACCEPT_URL` (URL fixa do servidor), `EMAIL_BACKEND`, `EMAIL_HOST`,
`EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS`,
`EMAIL_TIMEOUT` (10 segundos) e `DEFAULT_FROM_EMAIL`. Produção exige backend SMTP,
URL HTTPS e timeout positivo; testes usam locmem. Desenvolvimento local usa console:
**esse backend imprime o token; não encaminhe seu output a observabilidade compartilhada**.
O Compose é de desenvolvimento e usa as mesmas convenções; para testar SMTP nele,
injete explicitamente as variáveis EMAIL_* no ambiente do serviço api. Nunca versione
credenciais. O exemplo de URL localhost é apenas local e deve ser substituído no deploy.

Quotas configuráveis: `INVITATION_MANAGER_LIMIT=20`, `INVITATION_TENANT_LIMIT=100`,
`INVITATION_ISSUE_WINDOW_SECONDS=3600`, `INVITATION_ORIGIN_LIMIT=10`,
`INVITATION_TOKEN_LIMIT=10`, `INVITATION_ACCEPT_WINDOW_SECONDS=300`.
Redis usa a mesma conexão de login, mas contadores independentes com HMAC/TTL. Excesso
retorna 429 com Retry-After; Redis ou auditoria indisponível retorna 503 sem efetivar a
operação. Apenas REMOTE_ADDR é considerado; X-Forwarded-For arbitrário é ignorado.

Convite e auditoria são persistidos atomicamente. O email só é enviado após commit,
sem SMTP dentro da transação. O convite guarda apenas SHA-256 de token com 256 bits de
entropia. Sem frontend, o email entrega o token como texto e instrui o destinatário a
colocá-lo no body do aceite; nunca use query string ou logs para transmitir esse segredo.
Uma nova solicitação para o mesmo tenant/email revoga convites pendentes anteriores,
inclusive expirados, e entrega um novo token. Um 202 confirma recebimento da solicitação,
sem garantir entrega. Falha SMTP tenta revogar o pendente em nova transação auditada;
convites já aceitos são preservados. Alertas `invitation_delivery_unavailable` e
`invitation_compensation_unavailable` contém apenas IDs técnicos. No segundo caso, o
convite pode continuar válido: investigue e reemita. Não há worker, outbox nem retry
persistente; queda entre commit e envio também exige reemissão.

### Chamadas autenticadas

Obtenha cookie e token em `GET /api/v1/auth/csrf/`, faça login pelo fluxo existente e
obtenha novamente o token CSRF após sua rotação. Nas chamadas abaixo, envie o cookie
de sessão e `X-CSRFToken: <csrf-atual>`; exemplos são sintéticos, sem segredos reais:

```http
POST /api/v1/tenants/<tenant-uuid>/invitations/
Content-Type: application/json
X-CSRFToken: <csrf-atual>
Cookie: <cookies-do-cliente>

{"email":"operator@example.com","role":"OPERATOR"}
```

Novo usuário: obtenha CSRF mesmo sem sessão e envie:

```http
POST /api/v1/auth/invitations/accept/
Content-Type: application/json
X-CSRFToken: <csrf-atual>
Cookie: <cookie-csrf-do-cliente>

{"token":"<segredo-recebido-por-email>","username":"operator.alfa","password":"<senha-forte>"}
```

Email é derivado do convite. Django valida username e senha em relação à identidade
candidata. Não existe autenticação automática após o 201; use o login normal.

Usuário existente: faça login em sua conta, atualize CSRF e envie somente
`{"token":"<segredo-recebido-por-email>"}` à mesma rota. A sessão deve pertencer a
um User ativo cujo email persistido corresponda ao convite. Um cliente anônimo não
pode tomar uma conta existente. O convite não altera senha, email, username nem
Membership já existente; não promove nem reativa silenciosamente.

Para revogar acesso, envie `{"status":"INACTIVE"}` via PATCH na Membership.
A próxima requisição revalida o vínculo, mesmo com sessão ainda válida. Reativação é
explícita por PATCH e exige User ativo. Alteração de papel usa `{"role":"OPERATOR"}`
ou `{"role":"MANAGER"}`. Ambos podem mudar na mesma operação, com validação do estado
final. O último Manager elegível (User ativo + Membership MANAGER/ACTIVE) é protegido
por lock no Tenant. PATCH idempotente preserva updated_at e não duplica eventos.
Não há endpoints adicionais de listagem/revogação de Invitation nesta entrega.

### Emails legados e operação

Antes de migrar, faça backup e interrompa escritas de identidades. A migration valida
emails, remove espaços externos e converte ASCII para minúsculas; não altera aliases,
IDs ou senhas. Duplicados após normalização ou formatos incompatíveis interrompem a
migração sem escolher uma conta proprietária. Um operador autorizado deve verificar
posse por canal confiável e corrigir o cadastro sob procedimento controlado antes de
reexecutar. Não una contas nem apague usuários automaticamente. Emails vazios continuam
permitidos e o login por username continua funcionando. O preenchimento desses emails
exige o mesmo procedimento confiável, sem endpoint para Managers. A normalização não
é reversível para a capitalização/espaços originais.

ORM/SQL privilegiado pode contornar a regra do último Manager. Uma futura desativação
global de User deve preservar essa regra em todos os tenants afetados; essa operação
não integra o escopo atual. Consulte [ADR-009](docs/adr/ADR-009-tenant-membership-management-and-invitation-onboarding.md)
e [entrega NEG-19](docs/NEG-19-entrega.md) para locks, riscos e resultados reais.

### Validação

Use PostgreSQL 17 e Redis 7.4 exclusivos de teste. No PowerShell, com URLs sintéticas
ajustadas ao ambiente (127.0.0.1 evita resolução IPv6 lenta em algumas máquinas):

```powershell
$env:DJANGO_SETTINGS_MODULE = "config.settings.test"
$env:TEST_DATABASE_URL = "postgresql://negocia:test-password@127.0.0.1:55419/neg19_ci"
$env:TEST_REDIS_URL = "redis://127.0.0.1:56419/15"
uv sync --locked
uv run python manage.py check
uv run python manage.py makemigrations --check --dry-run
uv run python manage.py spectacular --validate --fail-on-warn
uv run pytest tests/unit
uv run pytest tests/integration
uv run pytest --cov=src --cov-branch
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run pre-commit run --all-files
```

Testes de locks usam conexões PostgreSQL independentes, barreiras e espera de locks
observada no servidor. Testes de entrega incluem commits reais além de captura de
callbacks. SQLite não é evidência de concorrência. Nenhum teste usa flushdb.


## NEG-27 — Cadastro de políticas de negociação

O módulo `policy` cadastra políticas gerais por credor (`portfolio_id=null`) ou
específicas de carteira. A identidade `NegotiationPolicy` permanece estável;
termos comerciais e critérios ficam em `NegotiationPolicyVersion` imutáveis.
A criação produz `enabled=true`, V1 `DRAFT`, `published_at=null`.
**Nenhuma política é aplicável sem uma versão publicada.** Publicação e revisões
serão implementadas no NEG-28; seleção e conflitos ficam nos NEG-31/32.

| Endpoint | Manager | Operator |
| --- | --- | --- |
| `POST /api/v1/tenants/{tenant_id}/policies/` | Criar | Negado |
| `GET /api/v1/tenants/{tenant_id}/policies/` | Listar | Listar |
| `GET /api/v1/tenants/{tenant_id}/policies/{policy_id}/` | Consultar | Consultar |

Autorização exige usuário, tenant e Membership ativos, sessão administrativa e
CSRF nas escritas. Credor e carteira devem estar ativos e vinculados ao tenant/
credor autorizado; consultas históricas aceitam pais inativos. Não há bypass de
superuser nem acesso comercial por sessão de consumidor. PATCH/PUT/DELETE não
são disponibilizados. Respostas usam `no-store, private` e `X-Correlation-ID`.

Payload exige `creditor_id`, `external_reference`, `name`, `terms`, `criteria` e
`priority` (0..1000); aceita `portfolio_id`, `effective_from`, `effective_until`
opcionais/nulos. Objetos aninhados rejeitam campos desconhecidos. Termos exigem:

- `discount_min_pct <= discount_initial_pct <= discount_max_pct`, de 0 a 99,99%.
- `max_installments`: 1..24; `min_installment_amount`: positivo Decimal(18,2).
- `min_down_payment_pct`: 0..99,99%; deve ser zero se máximo de parcelas for 1.
- `first_payment_max_days`: 0..365; `offer_expiry_hours`: 1..168; `currency`: BRL.

Valores monetários e percentuais são strings JSON, sem expoentes, NaN, infinitos,
arredondamento ou mais de duas casas. Respostas têm duas casas. Inteiros rejeitam
bool/float/string. Critérios opcionais: min/max_overdue_days (0..2^31-1) e
min/max_outstanding_amount (positivo), inclusivos e ordenados; null é sem limite.
Vigências exigem timezone explícito; são normalizadas para UTC e fim > início.
Prioridade é obrigatória, sem desempate automático. À vista é pagamento único,
sem entrada e sem mínimo de parcela; entrada parcelada será pagamento adicional,
não contado como parcela. O MVP não calcula valores nem configura juros.

Listagem filtra `creditor_id`, `portfolio_id`, `enabled=true|false`, com `offset=0`,
`limit=20`, máximo 100. Ordenação `created_at,id`, paginação SQL e carga em lote da
última revisão. Filtro UUID externo/inexistente retorna página vazia. Ausência de
`portfolio_id` inclui todos os escopos; não há filtro especial para escopo geral.

Policy + V1 + auditoria obrigatória `policy.create` (alvo POLICY) são atômicos.
Locks seguem Tenant → User → Membership → Creditor → Portfolio → Policy → Version.
Constraints PostgreSQL protegem relações compostas, unicidade por credor e limites
financeiros. SQLite não comprova integridade composta ou concorrência. SQL
privilegiado pode modificar registros e numeric com escala fixa pode arredondar;
a rejeição de escala é garantida nas fronteiras normais da aplicação.

Detalhes: [ADR-016](docs/adr/ADR-016-negotiation-policy-foundation.md) e
[relatório de entrega](docs/NEG-27-entrega.md). OpenAPI documenta os três endpoints,
CSRF, erros, filtros e exemplos; restrição de documentação em produção preservada.


## NEG-28 ? Versionamento e publica??o de pol?ticas

Cada nova revis?o ? um snapshot completo DRAFT, com n?mero atribu?do pelo servidor.
`latest_version` ? a ?ltima revis?o cadastrada, n?o a vers?o vigente. Uma vers?o
s? pode transitar de DRAFT para PUBLISHED, sem editar seus termos nem o hist?rico.

| M?todo | Sufixo de `/api/v1/tenants/{tenant_id}/policies/{policy_id}/` | Acesso |
| --- | --- | --- |
| POST | `versions/` | Manager |
| GET | `versions/` | Manager / Operator |
| GET | `versions/{version_id}/` | Manager / Operator |
| POST | `versions/{version_id}/publish/` | Manager |
| PATCH | `status/` | Manager |

Cria??o exige `expected_latest_version` inteiro JSON positivo, `terms`, `criteria`
e `priority`, com datas opcionais. O valor esperado ? conferido sob lock: duas
opera??es com o mesmo valor produzem uma revis?o e um 409 `version_conflict`.
Snapshot incompleto n?o herda campos da revis?o anterior. A pagina??o do hist?rico
usa `offset=0`, `limit=20` (m?ximo 100), `status=DRAFT|PUBLISHED` opcional e
`version DESC`; par?metros desconhecidos/repetidos s?o rejeitados.

Publica??o recebe `{}` e s? aceita o ?ltimo DRAFT. In?cio nulo resolve para o
mesmo instante UTC de `published_at`; in?cio futuro expl?cito ? preservado.
Publica??o retroativa, fim inv?lido e in?cio igual/anterior a outra publica??o
s?o bloqueados por 409. Replay retorna `replayed=true` e o mesmo snapshot, sem
alterar datas ou duplicar auditoria, ap?s conferir a autoriza??o atual.

Vig?ncia ? `[effective_from, effective_until)`. A publica??o posterior substitui
a anterior a partir do in?cio; ap?s expirar, nenhuma vers?o anterior ressurge.
Rascunhos e publica??es futuras n?o antecipam a substitui??o. N?o h? jobs nem
cancelamento de agendamento. `PATCH status/` recebe apenas `{"enabled": false}`
ou `true`, booleano JSON estrito. Desabilitar preserva snapshots; reativar exige
pais ativos e n?o reinicia prazos nem publica rascunhos. No-op n?o gera muta??o.

Sess?o administrativa, Membership ativa e CSRF nas escritas continuam obrigat?rios.
Hist?rico/replay aceitam pais inativos, mas n?o tenant suspenso ou autoriza??o
revogada. Consumidor e superuser sem Membership n?o t?m acesso. Respostas possuem
`no-store, private` e `X-Correlation-ID`. Falhas de hidrata??o persistida retornam
503 `policy_state_unavailable`, sem detalhes internos.

Muta??es e auditoria obrigat?ria s?o at?micas. Locks seguem a ordem Tenant-first
existente; isso serializa opera??es do mesmo tenant. Constraints e ?ndices novos
s?o aditivos. SQL privilegiado continua fora da garantia de imutabilidade; n?o
reverter o cat?logo de auditoria com eventos novos nem apagar hist?rico para isso.
NEG-29/30 reutilizar?o limites; NEG-31/32 cuidar?o da sele??o e preced?ncia. Ofertas
futuras devem referenciar a vers?o utilizada. N?o h? c?lculos financeiros aqui.

Limites de desconto: `version.terms.discount_limits` fornece limites inclusivos,
o desconto inicial do snapshot e decisões tipadas via `evaluate(Decimal("35"))`.
Não há ajuste automático de percentuais. Aceitação isolada não autoriza oferta.
Consulte [ADR-018](docs/adr/ADR-018-discount-limits.md) e
[entrega NEG-29](docs/NEG-29-entrega.md).

Detalhes: [ADR-017](docs/adr/ADR-017-policy-versioning-and-publication.md) e
[relat?rio de entrega](docs/NEG-28-entrega.md).


As leituras administrativas de vers?es (listagem, detalhe e resolu??o temporal)
ret?m os locks Tenant-first at? concluir valida??o e sele??o. Isso evita combinar
um root antigo com uma publica??o ou altera??o de enabled concorrente sob
READ COMMITTED. Essas leituras tamb?m serializam opera??es do mesmo tenant;
a valida??o de integridade permanece ativa. SQL privilegiado fora desse protocolo
n?o recebe essa garantia. Ver o acompanhamento P2 no ADR-017.

### Limites de pagamento (NEG-30)

`version.terms.payment_limits` valida condições já calculadas por meio de
`PaymentTerms`, com modalidades explícitas CASH/INSTALLMENTS, entrada adicional,
parcelas individuais e soma exata em centavos. Percentuais usam comparação inteira
sobre o total negociado. Prazos do primeiro pagamento e duração da oferta têm
avaliações independentes, sem relógio global. Decisões tipadas não autorizam ofertas.
Campos persistidos e contratos HTTP permanecem compatíveis; sem novas migrations.
Consulte [ADR-019, contratos e exemplos](docs/adr/ADR-019-payment-limits.md) e
[entrega NEG-30](docs/NEG-30-entrega.md).


### Seleção de candidatos (NEG-31)

`FindApplicablePolicies(DjangoPolicyCandidateRepository()).execute(context, debt_id)`
integra dívida autorizada e políticas comerciais. Revalida Membership/RBAC sob
locks Tenant-first, cadeia ativa e último snapshot financeiro. Usa um instante UTC
e data comercial de São Paulo para dias corridos de atraso. Retorna tuple imutável
de todas as publicações vigentes compatíveis, gerais e específicas da carteira;
limites de saldo/atraso são inclusivos. Não há fallback entre versões nem escolha
de vencedor (NEG-32), elegibilidade definitiva (NEG-39) ou endpoint novo.
Limite operacional: 1000 políticas relevantes, com erro explícito no excesso.
Consulte [ADR-020](docs/adr/ADR-020-policy-candidate-selection.md) para contratos,
SQL, concorrência e exemplos; [entrega NEG-31](docs/NEG-31-entrega.md) para validações.


### Resolução de políticas — NEG-32

`ResolveApplicablePolicy(DjangoPolicyResolutionRepository()).execute(context, debt_id)`
seleciona um único snapshot: carteira precede credor; maior prioridade vence dentro
do escopo; empate superior resulta em `POLICY_CONFLICT`, sem fallback ou mistura de
termos. Manager e Operator usam `policy:resolve`, revalidada sob locks Tenant-first.
Seleção, resolução e auditoria obrigatória compartilham a mesma transação.
Resultados: `SELECTED`, `NO_APPLICABLE_POLICY`, `POLICY_CONFLICT`, `DEBT_NOT_ELIGIBLE`.
Não é uma autorização permanente para futuras ofertas ou acordos.

Contratos, tabela de decisão e exemplos no
[ADR-021](docs/adr/ADR-021-policy-conflict-resolution.md).
Validações e medições em [NEG-32 — entrega](docs/NEG-32-entrega.md).

## Money e Pricing Engine — NEG-33 a NEG-37

`Money` em `modules.shared.domain.money` preserva o Decimal integral e sua escala.
`Money(Decimal("1.25998"), Currency.BRL)` conserva 1.25998; `.cents` só converte
valores exatamente representáveis em centavos. Os contratos existentes de
`exact_amount`, saldos, PolicyTerms e PaymentTerms continuam estritos em centavos.

`DiscountCalculator.initial(resolution)` usa o inicial da versão selecionada;
`requested(resolution, Decimal)` valida os limites e produz líquido/abatimento
EXATOS. R$0,01 com 50% gera líquido 0.005; com 99,99%, líquido 0.000001.

`PaymentCalculator.calculate(discount, mode, count, down_payment=None)` aplica
HALF_UP na fronteira contratual e guarda `conversion.exact`, `conversion.payable`,
`conversion.adjustment` assinado e `payable_discount`. Expõe `exact_total`,
`total`, `conversion_adjustment`, `minimum_down_payment_exact` e
`minimum_down_payment_payable`. Entrada mínima é calculada exatamente sobre o
total pagável e convertida por CEILING. Parcelas usam centavos inteiros, com
resíduos nas primeiras parcelas. Entrada explícita não representável em centavos
e total pagável zero são rejeitados.

`PaymentScheduler.generate(plan, first_payment_date)` usa os valores pagáveis,
âncora mensal e NO_ADJUSTMENT, sem arredondar. `PricingValidator.validate(...)`
recalcula representações exatas e pagáveis, ajustes, mínimos e calendário,
comparando a resolução original. Retorna FinancialAcceptance ou PricingRejection.
Aceitação financeira não autoriza oferta nem estabelece elegibilidade definitiva.

O domínio `modules.negotiation.domain` depende apenas dos contratos puros de
`modules.policy.domain` e `modules.shared.domain`. Não há persistência ou endpoints.
A composição é `PolicyResolution → desconto exato → plano pagável → calendário → validação`.

Exemplo completo, sintético e executável, sem serviços:

```sh
uv run python docs/examples/pricing_engine.py
```

Exemplo Money: cole em `uv run python`, executado na raiz:

```python
import sys
from decimal import Decimal

sys.path.insert(0, "src")
from modules.shared.domain.currency import Currency
from modules.shared.domain.money import Money

money = Money(Decimal("1.25998"), Currency.BRL)
conversion = money.to_payable()
assert conversion.exact.amount == Decimal("1.25998")
assert conversion.payable.amount == Decimal("1.26")
assert conversion.adjustment == Decimal("0.00002")
```

Decisões: [ADR-022](docs/adr/ADR-022-money.md),
[ADR-023](docs/adr/ADR-023-payment-schedule.md) e
[ADR-024](docs/adr/ADR-024-pricing-composition.md).
Validação e limitações no [relatório da Sprint 5](docs/SPRINT-05-entrega.md).
