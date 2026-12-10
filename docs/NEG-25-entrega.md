# NEG-25 — Entrega técnica de acesso autorizado do consumidor

Branch: `feat/NEG-25`. Baseline: `8e81bf98ec4e11d943edfd47c4648ec09b9b1877`.
Data: 2026-12-10. Não realizar merge automaticamente.

## 1. Implementação

Módulo consumer_access com domínio Python puro, ports tipados, casos de uso,
persistência PostgreSQL e cinco endpoints DRF. O consumidor consulta exclusivamente
suas dívidas autorizadas. O acesso público permanece indisponível: nenhum fornecedor
real foi definido e o startup rejeita habilitação por flag. Não há login por CPF,
KYC fictício, User administrativo de consumidor, frontend, negociação ou pagamentos.

## 2. Arquivos

Novos: `src/modules/consumer_access/` (domain/entities, application/context,
application/ports/access e debt_reader, application/use_cases/access, infrastructure/
store, debt_reader, providers, security, django/models, apps e quatro migrations,
interfaces/api/authentication, serializers, views e urls).

Auditoria: domain/entities e enums; infrastructure/django/models e migration 0010;
infrastructure/repositories/events e service; interfaces/api/serializers.
Configuração: settings/base e urls; `.env.example`. Documentação: README, este
relatório e ADR-015. Testes novos em tests/unit/consumer_access e
tests/integration/consumer_access. Testes históricos de auditoria/migração foram
adaptados para o catálogo tipado e para consultar models históricos no downgrade,
mantendo comparação de todas as colunas atuais após upgrade. CI preserva três jobs.

## 3. Decisões arquiteturais

Separação completa da identidade administrativa; ports específicos; sessão por
digest, uso único e locks Tenant-first; consultas SQL próprias em vez do repository
administrativo; auditoria obrigatória como parte da transação. Detalhes e riscos no
[ADR-015](adr/ADR-015-consumer-identity-and-authorized-debt-access.md).

## 4. Identidade

ConsumerPrincipal imutável valida tenant, customer, verification, grant e session
UUIDs. ConsumerContext carrega o principal e uma credencial transitória protegida
no repr. O leitor reautentica a sessão persistida e compara todo o principal:
construir contexto ou UUID manualmente não concede acesso. Não há username,
password, Membership, herança de User ou acesso por is_superuser.

## 5. Verificação

IdentityVerifier autentica evidência externa e associa tenant/customer. Persistem
somente método, provedor e referência técnica opaca, estado e timestamps UTC.
Referências de evidência são únicas e não reutilizáveis. Sem documentos, selfies,
biometria, evidência bruta ou CPF. Adapter indisponível em runtime; fakes só nos
testes. Não há integração pública concluída nem configuração de bypass.

## 6. Grants

Após verificação confiável, emissão atômica de verification/grant/audit. Credencial
aleatória de 256 bits `cg1_`, persistida por SHA-256, TTL de até 600 segundos.
Entrega pelo port SecureGrantDelivery somente em canal previamente verificado,
fora dos locks. Falha de entrega cancela o grant; auditoria indisponível não reverte
essa revogação de segurança. Nenhum endpoint ou comando recebe CPF/UUID para emitir.

## 7. Sessões

Exchange cria credencial independente `cs1_`, digest único e uma sessão por grant.
TTL absoluto de até 1800 segundos e nunca além da verificação. Sem sliding expiry,
refresh ou recuperação da credencial após resposta perdida. Consumo+sessão+auditoria
confirmam juntos. Falha de auditoria não consome o grant e não emite cookie.

## 8. Autenticação e CSRF

ConsumerSessionAuthentication/ConsumerPermission apenas nas consultas de consumidor;
autenticação global de staff preservada. Cookie host-only, HttpOnly, Secure,
SameSite=Lax e Path=/api/v1/consumer/. Não aparece em JSON. POST exchange/logout
validam CSRF explicitamente antes das quotas. Logout é idempotente e preserva
staff. Revoga sessão mesmo quando sua auditoria best effort falha. Corpos JSON
limitados a 1024 bytes, token estrito e respostas private/no-store/Vary:Cookie.
Payload/formato inválido recebe 400. Credencial estruturada inexistente, expirada,
consumida ou revogada recebe 403 genérico, seguindo a convenção DRF de cookie do projeto.

## 9. Criptografia e rate limiting

secrets.token_urlsafe(32), prefixos separados e digests SHA-256 de credenciais
aleatórias. Nenhum uso de CPF HMAC, UUID ou SECRET_KEY como credencial. Redis usa
Lua atômico e namespace consumer-access com HMAC separado, sem token bruto em
chaves. CONSUMER_RATE_HMAC_KEY independente, mínimo 32 caracteres e sem fallback.
Exchange: 5/token e 10/origem por 300s; leitura: 120/sessão e 300/origem por 300s.
REMOTE_ADDR, sem confiar em X-Forwarded-For. Outage retorna 503; excesso 429 com
Retry-After. Consultas e exchanges não compartilham quota com login/importação.

## 10. Constraints e migrations

FKs compostas verificação→customer, grant→verificação, sessão→grant e auditoria
consumidor→sessão. Validadas, NOT DEFERRABLE, ON UPDATE/DELETE RESTRICT. Chaves
únicas compostas nos pais, digests únicos, sessão única por grant e checks de
catálogo, estado, digest hexadecimal e timestamps. Revogação preserva consumed_at.
Migrations novas; migrations anteriores não foram alteradas. SQLite não comprova
integridade composta nem concorrência. Testes usam SQL direto e ORM, SQLSTATE,
constraint específica e pg_constraint. Upgrade populado preserva dados anteriores.

## 11. Endpoints

| Método | Path completo |
| --- | --- |
| GET | /api/v1/consumer/auth/csrf/ |
| POST | /api/v1/consumer/auth/exchange/ |
| POST | /api/v1/consumer/auth/logout/ |
| GET | /api/v1/consumer/debts/ |
| GET | /api/v1/consumer/debts/{debt_id}/ |

Todos indisponíveis em runtime normal. OpenAPI documenta cookie independente,
CSRF, credencial de uso único, paginação, 429/Retry-After, X-Correlation-ID,
sanitização, política de visibilidade e dependência externa. Sem token real de exemplo.

## 12. Visibilidade e consistência

Somente OPEN, tenant/credor/carteira ativos e contrato do próprio consumidor.
Allowlist: id, nome de exibição do credor (fallback legal_name), saldo string com
duas casas, BRL, due_date e balance_version vigente. Referência de contrato omitida
porque não existe estratégia aprovada de minimização. Projeção comparada ao último
snapshot via subqueries SQL; divergência retorna 503 sem dados e sem reparo.
Atualizações NEG-26 aparecem em saldo/versão. Não é motor de elegibilidade NEG-39.

## 13. Isolamento

Filtro SQL por tenant/customer e cadeia de pais consistente. Paginação LIMIT/OFFSET,
ordem created_at/id, limite 20/100 e sem N+1 de credor. Não há busca global de dívida,
CPF ou filtro em memória. TenantContext de staff, principal forjado, query de
tenant/customer/CPF, cookie administrativo e Bearer não substituem sessão válida.
UUID externo, encerrado, oculto e inexistente retornam o mesmo 404. Contagens
incluem apenas dívidas visíveis.

## 14. Auditoria tipada

STAFF preserva actor_id inteiro; CONSUMER possui UUIDs técnicos customer/session e
tenant obrigatório. SYSTEM para operações de infraestrutura autenticadas no port;
DECLARED e ANONYMOUS preservam a semântica histórica. Backfill não inventa ator
autenticado. Checks e FK composta rejeitam combinações inconsistentes. Catálogo:
verification confirm/revoke, grant issue/consume/revoke, session logout e debt
list/read. Targets explícitos: listagem usa sessão, detalhe só dívida autorizada.
Consulta não libera dados antes da auditoria obrigatória. Negações best effort não
associam UUID de terceiro a consumidor. Sem valores, CPF, token, digest ou evidência.

## 15. Concorrência

Tenant → Customer → Verification → Grant → Session. Revalidação depois dos locks.
Testes PostgreSQL com conexões independentes, events e pg_stat_activity comprovam
espera por locks. Duplo exchange confirma uma sessão/evento; exchange versus
revogação de grant/verificação/suspensão testa ambas as ordens de commit; logout
versus leitura também. Tenants distintos não se bloqueiam. Uma resposta já
autorizada pode terminar após revogação posterior; não há cancelamento retroativo.

## 16. Testes adicionados

Domínio e ports/use cases; formatos e separação de credenciais; contexto forjado;
emissão fail closed; evidência expirada/revogada/reutilizada; falha de entrega;
rollback de auditoria na emissão/exchange/leitura; segurança do logout; CSRF antes
de quotas; isolamento A1/A2/B1; visibilidade; projeção vigente e divergente;
allowlist; paginação SQL; Redis real, atomicidade, TTL, quotas e outages;
constraints SQL/ORM; upgrade populado e backfill; concorrência real com locks.

## 17. Validações reais da entrega inicial, antes do review

O CI do baseline foi confirmado: [Backend CI #45](https://github.com/Lisbooa16/negocia-ai/actions/runs/48641988990),
com Fast quality checks, Backend Validation e Docker Smoke Test aprovados.

Ambiente local: Python 3.11.1, PostgreSQL 17.12 e Redis 7.4.12 em projeto Docker
isolado `neg25-validation`, portas loopback 18025/55425/56325, volume próprio.
Credenciais não foram copiadas para relatório, logs ou comandos versionados.

| Validação | Resultado |
| --- | --- |
| uv sync --locked | Aprovado |
| manage.py check | Aprovado |
| makemigrations --check --dry-run | Sem alterações pendentes |
| spectacular --validate --fail-on-warn | Aprovado; schema sem warnings |
| pytest tests/unit | 673 aprovados sem serviços |
| pytest tests/integration | 1035 aprovados; mais um teste HTTP aprovado na suíte completa |
| pytest --cov=src --cov-branch --cov-report=term-missing | 1709 aprovados em 456,48s; cobertura 96% |
| ruff check / format --check | Aprovados |
| mypy src | 280 arquivos sem erros |
| pre-commit run --all-files | Todos os hooks aprovados |
| Docker Compose isolado | Build, health/readiness 200, usuário não root e migrate duas vezes aprovados |
| CI da branch NEG-25 | Três jobs aprovados no [Backend CI #46](https://github.com/Lisbooa16/negocia-ai/actions/runs/48650429293); revisão mais recente nos checks do [PR #17](https://github.com/Lisbooa16/negocia-ai/pull/17) |

A primeira execução integral de integração encontrou três testes históricos que
consultavam colunas atuais durante downgrade e uma limpeza de mock Redis; as
correções mantêm comparação de todos os dados após upgrade e consulta histórica
durante downgrade. Não houve flexibilização de CI ou constraints anteriores.
A coleta conjunta também detectou colisão entre os nomes dos pacotes de teste;
o arquivo unitário foi renomeado e a suíte completa passou depois da correção.

A revisão automática local rejeitou o comando de parada de Redis/PostgreSQL do
projeto isolado com `blocked by policy`, sem motivo detalhado. Esse teste local
de interrupção física não foi executado. Os testes de falha da aplicação passaram;
o workflow preservado executa seu próprio teste de interrupção em ambiente de CI.
O Docker Smoke Test do CI #46 aprovou efetivamente a interrupção e recuperação de
Redis e PostgreSQL. O PR #17 permanece draft, sem merge automático. A revisão final
ajusta payload inválido para 400 e documenta os headers de resposta também nos GETs;
os 38 testes de autenticação/consulta foram reexecutados e passaram após esse ajuste,
assim como schema e Mypy. Os checks do PR identificam a execução da revisão atual.

## 18. Cobertura

96% na execução completa com PostgreSQL 17.12 e Redis 7.4.12 reais: 1709 testes
aprovados (673 unitários e 1036 integrações), sem skips. São 152 testes novos em
relação aos 1557 do baseline. Relatório: 5235 statements, 168 não executados,
916 branches e 63 branches parciais. coverage.xml é gerado localmente e permanece
ignorado pelo Git, conforme o padrão anterior.

## 19. Limitações de segurança

Nenhum provedor de identidade/entrega/autoridade operacional real está integrado.
Referência técnica precisa de garantia contratual de ausência de dados pessoais;
regex não prova isso. SQL privilegiado continua capaz de alterar dados. O banco
indisponível pode impedir cancelamento após falha ambígua de entrega; integração
futura exige reconciliação/incident response. Tenant-first limita paralelismo no
mesmo tenant. Os contextos contêm segredo transitório e não devem ser serializados.
Ingress deve limitar corpo a 1024 bytes antes do Django. Sem alegação de LGPD integral.

## 20. Dependências para habilitação pública

Aprovar provedor, método e evidência; implementar verificador e canal de entrega
previamente verificado; autoridade operacional autenticada e auditável; tratamento
de entrega ambígua; startup checks de composição real; segredo independente em
secret manager; HTTPS/cookies; proxy/body caps; revisão de quotas/capacidade;
retenção de auditoria/verificações/sessões e controles de privacidade antes do piloto.

## 21. NEG-54 e Sprint 3

NEG-54 poderá consumir os contratos para UX/portal após resolver as dependências de
identidade e entrega. Esta entrega não implementa portal, negociação, pricing,
policy engine, acordos ou pagamentos. O encerramento técnico da Sprint 3 depende
também das validações finais e revisão/merge; nenhuma mudança de status no Jira,
declaração de piloto pronto ou merge automático foi realizada.

## Correções do Code Review — PR #17

Os dois apontamentos P2 foram tratados na mesma branch, sem merge:

1. Limite de body antes de CSRF/DRF: Content-Length é validado antes de qualquer
   parsing, e o stream original é lido com limite de 1025 bytes para rejeitar
   corpos acima de 1024. O stream aceito é rebobinado; CSRF recebe o HttpRequest
   Django original. CSRF continua antes de Redis/quota e do caso de uso. Há
   regressões para JSON, formulário, multipart e texto, com tamanho declarado,
   ausente e incorreto, comprovando que parser, CSRF e quota não são chamados
   para corpos excedentes.
2. Auditoria por operação e causa: CSRF_REJECTED, INVALID_CREDENTIALS,
   RATE_LIMITED e RESOURCE_NOT_FOUND_OR_OUT_OF_SCOPE são negações distintas;
   indisponibilidade de Redis usa FAILURE/RATE_LIMITER_UNAVAILABLE, enquanto
   inconsistência financeira, banco e auditoria obrigatória usam
   FAILURE/PERSISTENCE_FAILURE. A identidade é somente a comprovada na sessão;
   não há inferência de tenant ou target a partir de UUID externo. O catálogo
   inclui consumer.access.request para bootstrap. Sem resource_id, target_type
   e target_id ficam ambos nulos. Migration audit 0011 aditiva mantém registros
   anteriores e valida as novas combinações no PostgreSQL, preservando as regras
   administrativas.

Regressões verificam os motivos persistidos e seus outcomes, ausência de sucesso
falso/dados financeiros em falhas, constraints SQL e upgrade populado. Os testes
CSRF cobrem ausência e token incorreto sem consumir quota. Acesso público segue
desabilitado; identidade/entrega real e demais dependências do piloto permanecem.

Revalidação local deste review com PostgreSQL 17.12 e Redis 7.4.12 reais:

| Verificação | Resultado |
| --- | --- |
| Unitários sem serviços | 717 aprovados |
| Integração focada no consumidor | 140 aprovados |
| Suíte completa com cobertura de branches | 1794 aprovados, sem skips, em 677,99s |
| Cobertura global | 96%; 5254 statements, 167 não executados, 926 branches, 62 parciais |
| Novas regressões do review | 85: 44 unitários e 41 integrações |
| uv sync --locked | Aprovado |
| Django check e makemigrations --check --dry-run | Aprovados, sem migrations pendentes |
| spectacular --validate --fail-on-warn | Aprovado, sem warnings |
| Ruff, format e pre-commit --all-files | Aprovados |
| Mypy | 281 arquivos sem erros |

A suíte completa contém 717 unitários e 1077 integrações. A migration audit 0011
foi exercitada em banco vazio e em upgrade populado; os testes verificam o CHECK
audit_valid_result validado e SQLSTATE 23514 para combinações inválidas. Os três
jobs permanecem preservados; a execução do commit corrente está disponível nos
[checks do PR #17](https://github.com/Lisbooa16/negocia-ai/pull/17/checks).
