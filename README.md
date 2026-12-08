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

Os testes de integração atuais usam SQLite em memória. Readiness e validação completa com PostgreSQL pertencem a NEG-13.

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

Cada contexto cresce apenas quando houver comportamento. `domain` conterá Python puro e regras de negócio, sem Django, DRF, ORM ou adaptadores. `application` orquestrará casos de uso e declarará portas, dependendo apenas do domínio. `infrastructure` implementará essas portas e a persistência. `interfaces` exporá HTTP e fará a tradução de entrada e saída. A composição das implementações concretas pertence à borda da aplicação, nunca ao domínio ou aos casos de uso. O teste de arquitetura verifica imports estáticos das camadas existentes; hoje não há domínio ou aplicação a verificar.

Contextos previstos: `identity` (identidade), `tenancy` (organizações e isolamento), `debts` (dívidas), `policies` (políticas), `negotiation` (negociação e pricing), `agreements` (acordos), `payments` (pagamentos) e `channels` (canais). Os contextos se comunicam por contratos explícitos; não devem acessar ORM ou detalhes internos de outro módulo. Somente `identity` existe agora, por causa do User customizado exigido antes das primeiras migrações. A classe herda o comportamento padrão de AbstractUser, sem regras de tenant ou permissões de negócio. Autenticação de negócio será tratada em NEG-2. Nenhuma regra de negociação foi implementada.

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
