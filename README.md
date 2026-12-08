# Negocia AI

Base de um mon?lito modular com Python 3.11.1, Django 5.2 LTS, DRF e drf-spectacular. Depend?ncias e ferramentas de desenvolvimento s?o gerenciadas por `uv`, com vers?es exatas em `uv.lock`.

## Executar localmente

Instale o uv e o Python 3.11.1. No PowerShell, na raiz:

```powershell
uv sync --locked
Copy-Item .env.example .env
uv run python manage.py check
uv run python manage.py migrate
uv run python manage.py runserver
```

O `manage.py` adiciona `src` ao caminho de importa??o. N?o ? necess?rio ativar `.venv`. O ambiente local usa SQLite por padr?o; `.env` ? carregado sem sobrescrever vari?veis j? presentes no processo. Nenhum segredo real deve ser versionado.

- `GET /health/live/`: `200 {"status": "ok"}`, sem acessar banco ou servi?os externos.
- `/api/v1/schema/`: schema OpenAPI em desenvolvimento.
- `/api/v1/docs/`: Swagger UI em desenvolvimento (requer acesso ? CDN para os assets).

```powershell
uv run pytest
uv run python manage.py makemigrations --check --dry-run
uv run python manage.py spectacular --validate --fail-on-warn --file schema.yml
```

Os testes de integra??o atuais usam SQLite em mem?ria. Readiness e valida??o completa com PostgreSQL pertencem a NEG-13.

## Estrutura e limites

```text
manage.py
src/
  config/
    settings/{base,local,test,production}.py
    urls.py, wsgi.py, asgi.py
  modules/
    identity/infrastructure/django/  # User, AppConfig e migra??o inicial
tests/
  unit/
  integration/
docs/adr/
```

Cada contexto cresce apenas quando houver comportamento. `domain` conter? Python puro e regras de neg?cio, sem Django, DRF, ORM ou adaptadores. `application` orquestrar? casos de uso e declarar? portas, dependendo apenas do dom?nio. `infrastructure` implementar? essas portas e a persist?ncia. `interfaces` expor? HTTP e far? a tradu??o de entrada e sa?da. A composi??o das implementa??es concretas pertence ? borda da aplica??o, nunca ao dom?nio ou aos casos de uso. O teste de arquitetura verifica imports est?ticos das camadas existentes; hoje n?o h? dom?nio ou aplica??o a verificar.

Contextos previstos: `identity` (identidade), `tenancy` (organiza??es e isolamento), `debts` (d?vidas), `policies` (pol?ticas), `negotiation` (negocia??o e pricing), `agreements` (acordos), `payments` (pagamentos) e `channels` (canais). Os contextos se comunicam por contratos expl?citos; n?o devem acessar ORM ou detalhes internos de outro m?dulo. Somente `identity` existe agora, por causa do User customizado exigido antes das primeiras migra??es. A classe herda o comportamento padr?o de AbstractUser, sem regras de tenant ou permiss?es de neg?cio. Autentica??o de neg?cio ser? tratada em NEG-2. Nenhuma regra de negocia??o foi implementada.

## Ambientes e produ??o

`config.settings.local` ? o padr?o de `manage.py`; testes usam `config.settings.test`. WSGI e ASGI usam produ??o por padr?o. Para servidores, configure o caminho de importa??o e selecione explicitamente o ambiente:

```powershell
$env:PYTHONPATH = "src"
$env:DJANGO_SETTINGS_MODULE = "config.settings.production"
```

Injete `DJANGO_SECRET_KEY` forte (m?nimo 50 caracteres), `DJANGO_ALLOWED_HOSTS` com hosts expl?citos e `DATABASE_URL` PostgreSQL. A inicializa??o falha explicitamente se faltarem. `DEBUG` fica sempre desativado em produ??o, mesmo se a vari?vel pedir o contr?rio. HTTPS, cookies seguros e HSTS s?o exigidos (liveness ? isento do redirecionamento HTTPS para permitir sondas HTTP); termine TLS na infraestrutura e configure encaminhamento seguro conforme o ambiente. A valida??o da conex?o e implanta??o PostgreSQL ser? feita em NEG-13.

A documenta??o n?o tem rotas em produ??o por padr?o. Se `DJANGO_API_DOCS_ENABLED=True`, schema e Swagger exigem sess?o autenticada de usu?rio staff; o fluxo de login de neg?cio n?o faz parte desta base. Os demais endpoints DRF exigir?o autentica??o por padr?o, a ser detalhada em NEG-2. Liveness ? p?blico e independente de autentica??o. `DJANGO_CSRF_TRUSTED_ORIGINS` recebe origens HTTPS separadas por v?rgula quando necess?rio.

Persist?ncia e rel?gio do Django usam UTC (`USE_TZ=True`). Datas comerciais ser?o convertidas explicitamente com `zoneinfo.ZoneInfo("America/Sao_Paulo")` na fronteira apropriada; n?o tratar datas locais ing?nuas como instantes UTC.

## Depend?ncias e decis?es

Versione `pyproject.toml`, `uv.lock` e `.python-version`. Para instalar sem alterar o lockfile use `uv sync --locked`. Para adicionar depend?ncias use `uv add pacote` (ou `uv add --dev pacote`). `requirements.txt` ? apenas exporta??o de compatibilidade:

```powershell
uv export --no-dev --format requirements-txt --no-hashes --output-file requirements.txt
```

Decis?es: [ADR-001](docs/adr/ADR-001-monolito-modular.md), [ADR-002](docs/adr/ADR-002-arquitetura-hexagonal.md), [ADR-003](docs/adr/ADR-003-persistencia.md), [ADR-004](docs/adr/ADR-004-api-versionada.md).
