# NEG-21 — Cadastrar consumidores

Data: 2026-12-09 (America/Sao_Paulo). Branch: `feat/NEG-21`.
Baseline: `92f860de386c86ec448056e8cf5a122fa7396909`, confirmado em `origin/develop`.
Critérios consultados diretamente no Jira NEG-21. Nenhum merge automático.

## Implementação e decisões

O primeiro domínio de debts é Customer, separado de User/Membership, sem criação
automática de conta e sem vínculo direto com Creditor. Entidade frozen/slots contém
id e tenant_id UUID, full_name, cpf_fingerprint, cpf_key_version, created_at e
updated_at UTC. Nome normalizado preserva acentos, limita 255 caracteres e rejeita
controles. Apenas nome pode mudar; no-op preserva timestamp e auditoria.

CPF é um value object transitório: aceita string com onze dígitos ASCII ou
pontuação convencional, preserva zeros e verifica os dois dígitos, rejeitando
sequências repetidas, coerção numérica, Unicode numérico e caracteres arbitrários.
Não é prova de identidade civil. CPF/nome/fingerprint não aparecem em repr de domínio.

HMAC-SHA-256 usa chave dedicada Base64 de 32+ bytes, domínio da estratégia, versão,
UUID binário do tenant e CPF normalizado. Formato canônico e limitações constam na
[ADR-010](adr/ADR-010-customer-identity-and-tenant-scoped-cpf-protection.md). O banco
guarda somente pseudônimo e versão; não guarda CPF reversível nem chave. Unicidade
PostgreSQL `(tenant, cpf_fingerprint)` exclui versão. Índice tenant/created_at/id
suporta paginação SQL; FK de tenant usa PROTECT. Constraints também validam formato
do fingerprint, nome não vazio, versão e ordem dos timestamps.

Port de fingerprint e repository são explícitos; use cases não importam ORM.
Repository retorna Customer e CustomerPage tipados. Consulta interna por fingerprint
sempre exige contexto e tenant, preparando a importação futura sem endpoint público.

## Configuração e consistência criptográfica

Variáveis: CUSTOMER_CPF_HMAC_KEY e CUSTOMER_CPF_HMAC_KEY_VERSION. Produção valida
formato/comprimento/versão ao iniciar, sem fallback; local bloqueia cadastros com
503 até configuração válida e inicialização. Testes usam exclusivamente chave
sintética independente. README e .env.example documentam geração local segura.

`initialize_customer_cpf_key` cria singleton com versão e verificador HMAC de domínio
separado, sob advisory lock transacional PostgreSQL e lock da linha existente. É
idempotente somente para configuração compatível. Cadastros nunca inicializam a
chave automaticamente. Registro ausente com consumidores bloqueia inicialização.
Fingerprint, criação e busca interna verificam o anchor persistido; chave ou versão
divergente falha fechada. O segredo não é persistido ou incluído em erros.

Rotação e correção de CPF estão fora do escopo. A ADR descreve reobtenção/reimportação
autorizada, reconciliação aos UUIDs existentes e migração controlada futura. Recuperação
normal requer restaurar a chave original; apagar o anchor não é procedimento válido.

## API e RBAC

| Endpoint | Resultado |
| --- | --- |
| GET `/api/v1/tenants/{tenant_id}/customers/` | count/offset/limit/results, ordem created_at/id, limite 1–100, padrão 20 |
| POST `/api/v1/tenants/{tenant_id}/customers/` | full_name + CPF write-only, 201 |
| GET `/api/v1/tenants/{tenant_id}/customers/{customer_id}/` | id/full_name/created_at/updated_at, 200 |
| PATCH `/api/v1/tenants/{tenant_id}/customers/{customer_id}/` | somente full_name, 200 |

| Permissão | Manager | Operator |
| --- | --- | --- |
| customer:list | Sim | Sim |
| customer:read | Sim | Sim |
| customer:create | Sim | Não |
| customer:update | Sim | Não |

Autenticação por sessão, User/Membership/Tenant ativos, sem bypass staff/superuser.
Mutações exigem CSRF. Tenant vem exclusivamente do contexto autorizado. Serializers
estritos rejeitam identidade, timestamps, versão, fingerprint e campos desconhecidos;
CPF numérico não sofre coerção. CPF e filtros desconhecidos em query são rejeitados.
Não existem DELETE, exportação, consulta por CPF/fingerprint ou cadastro global.

Falhas usam mensagens controladas: 400 validação, 403 autorização/CSRF, 404 idêntico
para ausente/externo, 409 duplicidade, 503 auditoria/persistência/configuração.
Todos os responses DRF de Customer usam no-store/private, never_cache e correlation
ID. Proteções sensitive_post_parameters/sensitive_variables cobrem o relatório de
erro Django; observabilidade externa precisa de sanitização adicional para JSON.
OpenAPI documenta autenticação, CSRF, paginação, campos e códigos; a política de
documentação restrita em produção permanece a existente.

## Isolamento, concorrência e auditoria

require_context executa antes de queries; entidade de tenant divergente falha antes
de SQL. Filtros ORM incluem tenant antes de buscar UUID ou fingerprint. Paginação
usa count e slice no banco, sem carregar toda a coleção. IDs externos nunca são
resolvidos globalmente e não aparecem nos eventos de negação.

authorized_operation preserva pré-validação e revalidação sob locks na ordem
Tenant → User → Membership → Customer. Constraint PostgreSQL resolve duplicidade
real; somente a constraint esperada é traduzida para conflito, sem mascarar outros
IntegrityError. Atualizações bloqueiam a linha e preservam a identidade.

customer.create/update e target CUSTOMER entram no catálogo por migration nova.
Mutação e evento obrigatório são atômicos; falha de auditoria ou rollback externo
reverte ambos. No-op não gera evento de mudança. Denials/failures pós-rollback
reutilizam o handler com audit_action explícita, sem classificação como Creditor,
com tenant apenas quando sua autorização foi comprovada. Eventos não contêm nome,
CPF, fingerprint, segredo ou payload. Correlation ID vincula resposta e evento.

## Arquivos criados e modificados

Criados:

- `src/modules/debts/domain/{customer,cpf,exceptions}.py`.
- `src/modules/debts/application/ports/{customer_repository,cpf_fingerprinter}.py`.
- `src/modules/debts/application/use_cases/{create_customer,get_customer,list_customers,update_customer}.py`.
- `src/modules/debts/infrastructure/django/{apps,models}.py` e `migrations/0001_initial.py`.
- `src/modules/debts/infrastructure/django/management/commands/initialize_customer_cpf_key.py`.
- `src/modules/debts/infrastructure/repositories/django_customer_repository.py`.
- `src/modules/debts/infrastructure/security/{cpf_hmac,hmac_cpf_fingerprinter}.py`.
- `src/modules/debts/interfaces/api/{serializers,views,urls}.py` e inicializadores de pacotes necessários.
- `src/config/settings/customers.py`.
- `src/modules/audit/infrastructure/django/migrations/0005_remove_auditevent_audit_valid_target_and_more.py`.
- `tests/unit/debts/{test_customer_domain,test_cpf_hmac}.py`.
- `tests/integration/debts/{conftest,test_api,test_persistence,test_concurrency,test_migrations}.py` e inicializador.
- `docs/adr/ADR-010-customer-identity-and-tenant-scoped-cpf-protection.md` e este relatório.

Modificados:

- `src/config/settings/{base,local,test,production}.py` e `src/config/urls.py`.
- `src/modules/identity/domain/permissions.py` e `interfaces/api/errors.py`.
- `src/modules/audit/domain/enums.py`.
- `tests/integration/test_production.py` (chave sintética explícita e testes de rejeição).
- `.env.example`, `compose.yaml`, `.github/workflows/ci.yml` e `README.md`.

Nenhuma migration histórica foi alterada; dependências/lockfile, testes anteriores
e os três jobs de CI foram preservados.

## Matriz de testes de segurança

| Garantia | Evidência automatizada |
| --- | --- |
| CPF estrito, check digits, zeros, repr/erros | Unitários do domínio |
| Separação HMAC por tenant/chave/versão/domínio | Unitário criptográfico e vetor HMAC independente na integração |
| Persistência sem CPF/chave, constraint real | Inspeção SQL das colunas/valores, duplicidade e erros não relacionados |
| Ausência de contexto e entidade divergente | Assert de zero queries antes da rejeição |
| Isolamento por fingerprint/UUID | Dois tenants, SQL escopado, 404 equivalente |
| RBAC e revogação | Manager/Operator/externo/superuser/inativos, mudança na próxima requisição |
| Payload estrito e CSRF | Campos proibidos, coerção numérica, APIClient enforce_csrf_checks |
| Falha/alteração da chave | Chave ausente, curta, inválida, divergente, versão divergente e anchor ausente |
| Bootstrap controlado | Comando explícito, idempotência, ausência com consumidores e concorrência |
| Atomicidade | Falha de append reverte criação/alteração e rollback externo remove evento |
| Auditoria e privacidade | Correlação, duplicidade sanitizada, negação global/escopada, no-op, caplog/metadata |
| Paginação/cache | LIMIT/OFFSET no SQL, ordem estável, filtros inválidos e cabeçalhos privados |
| Concorrência real | CPF igual no mesmo tenant e em distintos, suspensão, revogação, mudança de papel, updates e bootstrap |
| Migrations | Banco vazio e snapshot de tenants/credores/users/memberships/convites/sessões/audit preservado |

## Validações

Foram adicionados **140 testes**: 55 unitários, 80 de integração debts e 5 de
configuração de produção. Baseline preservado: 648 → **788 testes aprovados**.

| Comando / verificação | Resultado real |
| --- | --- |
| `uv sync --locked` | Aprovado; lockfile preservado |
| `uv run python manage.py check` | Sem problemas |
| `uv run python manage.py makemigrations --check --dry-run` | Sem mudanças pendentes |
| `uv run python manage.py spectacular --validate --fail-on-warn` | Aprovado, saída direcionada a arquivo temporário |
| `uv run pytest tests/unit` | 330 aprovados |
| `uv run pytest tests/integration` | 458 aprovados; um aviso no teardown do banco, descrito abaixo |
| `uv run pytest --cov=src --cov-branch --cov-report=term-missing` | 788 aprovados; 96% global; execução incluiu também XML/JUnit e opções de recriação dos bancos exclusivos |
| `uv run pytest tests/integration/debts` após ajuste final dos índices | 80 aprovados, sem avisos |
| `uv run ruff check .` | Aprovado |
| `uv run ruff format --check .` | 252 arquivos já formatados |
| `uv run mypy src` | Sem erros em 184 arquivos |
| `uv run pre-commit run --all-files` | Aprovado; hooks também executados explicitamente nos arquivos novos ainda não rastreados |
| Compose build/up --wait | Aprovado em projeto isolado, PostgreSQL 17 e Redis 7.4 |
| Compose migrate duas vezes / check | Primeira aplicação em banco vazio, segunda sem pendências, check sem problemas |
| Inicialização da chave duas vezes | Aprovada e idempotente |
| Readiness e usuário do container | ready e UID 10001 (não root) |

Cobertura global: 2.504/2.598 linhas (96,38%), 385/416 branches (92,55%);
medida combinada do relatório arredonda a 96%. debts: 401/405 linhas e 50/52 branches,
**98,69% combinados**. Domínio e casos de uso debts atingiram 100% de linhas/branches.
Os caminhos não cobertos incluem versão inválida de entidade no adapter e UUID HTTP
malformado; não foram criados testes artificiais para elevar o percentual. Settings
de produção são exercitados em subprocessos e não entram nessa medição de cobertura.

Serviços exclusivos: containers `neg21-test-postgres` e `neg21-test-redis`, portas
55421/56421 em loopback; bancos separados para integração e cobertura e Redis /15 e
/14, respectivamente. Nenhum banco/Redis de desenvolvimento ou produção foi usado.
No Windows, `localhost` apresentou aproximadamente dois segundos por conexão Redis;
as execuções finais usaram `127.0.0.1`. Execuções iniciais interrompidas e um conflito
de recriação do banco temporário foram substituídos por bancos de teste independentes.

A execução isolada de integração terminou com aviso de statement timeout ao remover
o banco de teste no teardown, após os 458 testes aprovados. A execução completa com
cobertura terminou sem esse aviso. O reteste final de debts também terminou sem
avisos. Não houve flexibilização de timeout/validações do projeto para aprovar testes.

O ajuste final desativou o índice implícito da FK tenant porque os índices compostos
de unicidade e paginação já começam por tenant. Ele foi aplicado somente à migration
nova desta entrega e revalidado com os 80 testes debts, makemigrations e Compose em
outro banco vazio. Não há UniqueConstraint tenant/id adicional nesta entrega: a
estratégia concreta de FK composta será definida no NEG-23, evitando índice redundante
antes de existir essa necessidade.

Os jobs Fast quality checks, Backend Validation e Docker Smoke Test foram preservados.
As validações acima são locais; execução remota do GitHub Actions não foi disparada
nem declarada aprovada nessa etapa. A entrega inicial foi preparada na branch solicitada.

## Ajustes do code review P2 — proteção da chave em produção

Produção passa a rejeitar a chave sintética pública do repositório, chaves compostas
por um único byte repetido e reutilização de SECRET_KEY, LOGIN_RATE_HMAC_KEY e senhas
configuradas de SMTP, PostgreSQL e Redis. A comparação considera tanto o texto literal
quanto a representação Base64 decodificada, com erros sanitizados e variáveis marcadas
como sensíveis. Essas barreiras não comprovam entropia; geração criptograficamente
segura e secret manager continuam obrigatórios.

Testes de configuração de produção agora usam chave aleatória gerada durante a
execução. A fixture pública permanece apenas nos settings de teste e no smoke com
settings locais. Foram adicionadas 17 regressões, incluindo bytes repetidos com
32/64 bytes e reutilização de cinco tipos de segredo em duas representações.

Validação desta revisão: 32 testes de configuração de produção aprovados, 330
unitários aprovados, Django check e ausência de migrations pendentes, Ruff, Mypy
(184 arquivos) e pre-commit aprovados. A suíte completa de 788 testes e a cobertura
da seção anterior pertencem à validação inicial; não foram reexecutadas localmente
para esta alteração restrita à configuração de produção. O total coletado passa
a 805 testes; a execução completa ficará no CI após o push solicitado pelo usuário.

As recomendações não bloqueantes também foram incorporadas: README/ADR exigem
verificação da âncora antes da liberação de tráfego, e o repository documenta que
TenantContext valida escopo, mas não autentica nem autoriza o ator. Chamadores HTTP
devem manter authorized_operation e sua transação durante as mutações; chamadores
operacionais devem estabelecer autorização explicitamente.

## Limitações, riscos e integrações futuras

Nome continua em texto no banco; exigir controle de acesso e criptografia de
armazenamento/backups/transporte na infraestrutura. Fingerprint continua dado
pessoal; comprometimento da chave permite enumeração dentro do escopo conhecido.
Anchor protege erros de configuração, não administradores capazes de adulterar
banco e segredos simultaneamente. Não há rotação completa, correção de identidade,
RLS, exclusão, retenção automática ou alegação de conformidade integral LGPD.

Antes do piloto: definir retenção/base legal e procedimentos de correção/eliminação,
revisar RLS e impedir captura de corpos JSON, parâmetros SQL, nomes, CPFs e segredos
em proxies, APM e logs de erro. Esses mecanismos externos não são controlados por
esta implementação.

NEG-22 pode introduzir Portfolio sem modificar a identidade de Customer. NEG-23
deverá relacionar Contract a Customer e Creditor no mesmo tenant. NEG-24 poderá
reutilizar normalização, fingerprint e get_by_fingerprint escopado para importação
autorizada, sem lookup global ou troca silenciosa de chave. Nenhuma dessas funções
futuras foi implementada nesta entrega.
