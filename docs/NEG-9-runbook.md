# NEG-9 — Execução local e operação

## Desenvolvimento

Backend mantém os comandos do README. Não habilitar CONSUMER_ACCESS_ENABLED no
ambiente runtime: a composição exige identidade/delivery homologados e continua
falhando fechada. Nunca copiar .env do backend para frontend.

```powershell
uv sync --locked
docker compose up -d postgres redis
docker compose run --rm api python manage.py migrate --noinput
docker compose up -d api frontend
# SPA e proxy: http://localhost:8080
cd frontend
npm ci
npm run dev
# SPA local: http://127.0.0.1:5173, API por proxy em :8000
```

O Vite aceita API_PROXY_TARGET apenas no processo de desenvolvimento para escolher
o backend local. Nenhuma variável VITE contém credenciais. Não usar o dev server
como servidor de produção. Não há cadastro público staff. Provisionamento de
User, Membership e tenant segue o runbook existente de NEG-2.

## Verificações

```powershell
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run pre-commit run --all-files
$env:DJANGO_SETTINGS_MODULE='config.settings.test'
uv run python manage.py check
uv run python manage.py makemigrations --check --dry-run
uv run python manage.py spectacular --file frontend/openapi.yaml --validate --fail-on-warn
cd frontend
npm run api:generate
npm run typecheck
npm run lint
npm run test:coverage
npm run build
npx playwright install chromium
npm run e2e
```

Os testes públicos exigem a API real do compose em :8000; verificam o gate fechado.
Para regressão backend usar TEST_DATABASE_URL e TEST_REDIS_URL dedicados conforme
README. Não reutilizar banco, Redis ou CPF reais. Testes de migrations completos
podem demorar dezenas de minutos; isso não é SLA da aplicação.

## E2E autenticado isolado

Os scripts `tests/e2e_server.py`, `tests/e2e_control.py` e `tests/e2e_fixtures.py`
usam exclusivamente o banco `neg9_browser` no PostgreSQL de teste em 127.0.0.1:55459
e Redis de teste em 127.0.0.1:56459/13. Credenciais desses containers são sintéticas.
Criar os serviços dedicados e o banco antes de executar. O script de servidor faz
migrations, inicializa a chave sintética de CPF antes dos fixtures e instala
autoridades sintéticas somente depois do startup normal, em processo de teste.

```powershell
docker run -d --name neg9-test-postgres -e POSTGRES_USER=neg9 -e POSTGRES_PASSWORD=neg9-test-only -e POSTGRES_DB=neg9_test -p 127.0.0.1:55459:5432 postgres:17
docker run -d --name neg9-test-redis -p 127.0.0.1:56459:6379 redis:7.4
docker exec neg9-test-postgres createdb -U neg9 neg9_browser
cd frontend
npm run build
npx playwright test --config playwright.synthetic.config.ts
```

Não importar esses scripts por módulos runtime. O gateway sintético não realiza
Pix real. Confirmações são evidências sintéticas processadas pelo inbox real,
apenas no banco dedicado. Não há endpoint HTTP para manipular fatos de teste.
Arquivos .e2e-fixture.json, relatórios HTML, traces e node_modules são ignorados.

O fixture Playwright inicia e encerra seu próprio backend em :8001 por projeto,
com namespace de quotas isolado e limites reais preservados. A porta deve estar
livre; não iniciar o servidor manualmente. Os projetos executam sequencialmente.
O navegador usa o build estático via preview e a mesma CSP do Nginx. O relógio
sintético de expiração fica em arquivo ignorado, acessível apenas aos scripts de
teste. Não executar simultaneamente os dois comandos Playwright no mesmo projeto.

## Produção

Dockerfile frontend usa build Node 22 e Nginx unprivileged, porta 8080. O compose
continua sendo de desenvolvimento; produção exige ingresso TLS, configuração
Django production, cookies Secure, HSTS e segredos operacionais existentes.
CSP permite estilos em atributos para Recharts/Radix e impede scripts inline.
Proxy não faz cache de API e preserva Host. Validar CSRF_TRUSTED_ORIGINS no ingresso
apenas quando a topologia exigir origens explicitamente autorizadas.

Não alterar o gate público para demonstrar o frontend. Homologar identidade,
delivery, Pix, retenção, auditoria e privacidade antes de qualquer acesso externo.
Na indisponibilidade do Redis, novos logins, quotas consumer e relatórios falham
fechados; não há fallback permissivo. Erros do dashboard não são convertidos em
zero. Uma cobrança ambígua deve ser investigada/reconciliada pelo NEG-8; não criar
chave nova, liberar hold, editar estado financeiro ou instruir pagamento repetido.

Rollback da SPA pode usar imagem anterior. Não reverter migrations de auditoria
ou acordos após haver eventos/compromissos reais. A migration 0025 é aditiva de
catálogo e preserva todos os eventos históricos. Nenhum rollback remove fatos.
