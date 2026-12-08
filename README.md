# Negocia AI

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

Contextos previstos: `identity` (identidade), `tenancy` (organizações e isolamento), `debts` (dívidas), `policies` (políticas), `negotiation` (negociação e pricing), `agreements` (acordos), `payments` (pagamentos) e `channels` (canais). Os contextos se comunicam por contratos explícitos; não devem acessar ORM ou detalhes internos de outro módulo. `identity` contém o User customizado; `tenancy` implementa empresas contratantes e credores. A classe herda o comportamento padrão de AbstractUser, sem regras de tenant ou permissões de negócio. Autenticação de negócio será tratada em NEG-2. Nenhuma regra de negociação foi implementada.

## Ambientes e produção

`config.settings.local` é o padrão de `manage.py`; testes usam `config.settings.test`. WSGI e ASGI usam produção por padrão. Para servidores, configure o caminho de importação e selecione explicitamente o ambiente:

```powershell
$env:PYTHONPATH = "src"
$env:DJANGO_SETTINGS_MODULE = "config.settings.production"
```

Produção e testes não carregam `.env`; em produção, as configurações devem vir do ambiente do processo.

Injete `DJANGO_SECRET_KEY` forte (mínimo 50 caracteres), `DJANGO_ALLOWED_HOSTS` com hosts explícitos e `DATABASE_URL` PostgreSQL. A inicialização falha explicitamente se faltarem. `DEBUG` fica sempre desativado em produção, mesmo se a variável pedir o contrário. HTTPS, cookies seguros e HSTS são exigidos (liveness é isento do redirecionamento HTTPS para permitir sondas HTTP); termine TLS na infraestrutura e configure encaminhamento seguro conforme o ambiente. A validação da conexão e implantação PostgreSQL será feita em NEG-13.

A documentação não tem rotas em produção por padrão. Se `DJANGO_API_DOCS_ENABLED=True`, schema e Swagger exigem sessão autenticada de usuário staff; o fluxo de login de negócio não faz parte desta base. Os demais endpoints DRF exigirão autenticação por padrão, a ser detalhada em NEG-2. Liveness é público e independente de autenticação. `DJANGO_CSRF_TRUSTED_ORIGINS` recebe origens HTTPS separadas por vírgula quando necessário.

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
Não há exclusão nos casos de uso nem endpoints públicos nesta etapa.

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

O NEG-18 deverá autenticar, verificar tenant/Membership ativa e autorizar a ação
antes de construir o contexto com a PK do usuário. URLs e headers são apenas
seletores; o resolver operacional não deve ser ligado a HTTP. O contrato futuro
prevê 403 sem revelar tenants não autorizados e 404 idêntico para recurso ausente
ou de outro tenant após autorização. Não há endpoints de negócio nesta entrega.

ORM direto e SQL bruto continuam privilegiados e podem contornar os ports;
sem RLS não existe garantia absoluta contra código que ignore esses contratos.
Relacionamentos futuros devem ser resolvidos pelo mesmo contexto e avaliar
integridade composta no banco. Workers deverão receber e revalidar tenant_id
explicitamente. Cache futuro usará
`negocia:{environment}:{tenant_id}:{resource}:{identifier}`, sem substituir a
fonte de verdade de permissões. Consulte o
[ADR-006](docs/adr/ADR-006-contexto-explicito-de-tenant.md) para os contratos e riscos.
