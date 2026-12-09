# NEG-19 — Gerenciamento de usuários por tenant

Data: 2026-12-08 (America/Sao_Paulo). Branch: `feat/NEG-19`.
Baseline: `5c592dcba61f15d323229f0b7510f6da2c94f27f` (`origin/develop`, NEG-20).

## Implementação e decisões

Identidade global permanece em User; permissões organizacionais ficam na Membership.
Managers ativos administram apenas seu tenant, sem bypass para staff/superuser e sem
alterar email, username, senha ou User.is_active de terceiros. PATCH aceita somente
role/status, valida o estado final atomicamente, preserva identidade/created_at e só
atualiza updated_at quando há mudança. Reativação exige User ativo. O último Manager
elegível é protegido com 409, inclusive em operações concorrentes e autorrevogação.

Invitation imutável no domínio e persistida com UUID, tenant, email normalizado, role,
token_digest, status PENDING/ACCEPTED/REVOKED, invited_by, accepted_by e timestamps UTC.
Referências de atores usam PROTECT. Constraints cobrem unicidade do digest, um pendente
por tenant/email, catálogos e consistência temporal. Expiração é derivada de expires_at.
O token usa 32 bytes aleatórios e SHA-256; o original só transita pela geração, email
e corpo do aceite. Nenhuma resposta de emissão revela token ou existência de User.

User ganha normalização ASCII em minúsculas sem espaços externos e unicidade parcial
de emails não vazios. O banco rejeita representações não canônicas, evitando divergência
entre Python e collation Unicode. Não há tratamento especial de aliases/provedores.
Contas antigas sem email continuam autenticando. A migration valida antes de atualizar,
interrompe em duplicados/endereços incompatíveis e preserva contas, senhas e vínculos.
Remediação exige verificação operacional de propriedade; nunca há escolha automática.

## Endpoints e fluxos

| Endpoint | Resultado |
| --- | --- |
| GET `/api/v1/tenants/{tenant_id}/memberships/` | Paginação SQL, filtros role/status, limite 100, ordem created_at/id |
| GET `/api/v1/tenants/{tenant_id}/memberships/{membership_id}/` | Consulta restrita ao tenant; ausente/externo: mesmo 404 |
| PATCH `/api/v1/tenants/{tenant_id}/memberships/{membership_id}/` | Alteração explícita e auditada de role/status; revogação na próxima requisição |
| POST `/api/v1/tenants/{tenant_id}/invitations/` | Resposta genérica 202; reemissão revoga pendentes anteriores |
| POST `/api/v1/auth/invitations/accept/` | 201; novo User ou sessão existente com email correspondente; sem login automático |

Novo usuário envia token/username/password; email é obtido do convite. Django valida
username e senha considerando a instância candidata e aplica set_password. Usuário
existente envia somente token com sessão válida. Não há vinculação anônima de uma conta
existente. Uma Membership existente não é promovida nem reativada por aceite.

Criação do convite e auditoria confirmam antes de transaction.on_commit entregar email.
Falha SMTP gera alerta sanitizado e tenta revogação compensatória auditada; convites
aceitos não são revogados. Falha da compensação gera alerta separado e não afirma
revogação. Reemissão é o mecanismo de recuperação, com token independente. PostgreSQL
é a fonte de verdade para estado e replay; Redis nunca decide validade do convite.

## Segurança, concorrência e auditoria

Todos os caminhos normais serializam pela linha Tenant. A ordem é Tenant → Users por
PK → Memberships por UUID → Invitation/recurso. authorized_operation mantém a
pré-validação, bloqueia ator/alvo ordenadamente e revalida sob locks antes da mutação.
Aceite usa consulta preliminar só para selecionar o tenant, depois reconsulta estado
e expiração sob lock. Constraints resolvem disputas de identidades e vínculos; erros
de integridade são convertidos em resposta segura após rollback.

Auditoria inclui invitation.create/accept/revoke/delivery_failed, membership.create e
as alterações existentes de role/status, com novo alvo INVITATION. Transições carregam
metadata tipada de valores anteriores/novos. Falha obrigatória reverte toda a operação,
inclusive criação de User. Aceite anônimo mantém actor_verified=False; accepted_by e
Membership identificam o destinatário criado. Eventos relacionados compartilham
correlação. O adapter declara a ação explicitamente; o handler não classifica falhas de
Membership/Invitation como credor. Contexto autorizado é preservado após rollback;
negações sem prova/contexto permanecem globais. Nenhum segredo/email é auditado.

CSRF é explícito também no aceite anônimo. Quotas Redis têm namespace separado do
login, HMAC para identificadores e Lua atômico com TTL. Defaults: 20/Manager e
100/tenant por hora; 10/origem e 10/token por 5 minutos. Excesso retorna 429/Retry-After;
Redis indisponível retorna 503 antes de criar/consumir convite. Não há flushdb.

## Matriz de testes

| Área | Evidência automatizada |
| --- | --- |
| RBAC e isolamento | Manager, Operator, sem vínculo, staff/superuser, alvo externo, filtros/campos proibidos |
| Identidade | Conta nova/existente, sessão incompatível, email único, senhas inválidas, username inválido, ausência de login automático |
| Membership | Alteração conjunta/idempotente, timestamps, revogação na próxima requisição, reativação de User inativo, último Manager |
| Convites | Digest sem segredo persistido, expiração, replay, reemissão, ausência de promoção/reativação implícita |
| Concorrência PostgreSQL | Managers se desativando/rebaixando, ator revogado, mesmo convite, reemissão/revogação/suspensão/desativação, emails/usernames concorrentes, Users compartilhados |
| Auditoria | Atomicidade de convite/aceite/mutações, rollback de User, ações corretas, correlação, ator anônimo, ausência de segredos |
| Email | Commit real fora de atomic, rollback real sem envio, transporte falho, compensação falha e aceite preservado |
| CSRF e Redis | Cliente real com sessão/CSRF, origem/token/Manager/tenant, TTL, concorrência, 429/Retry-After, 503 sem consumo |
| Migrations | Banco vazio, baseline populado, email vazio/canônico, duplicados controlados, preservação de sessões/Memberships/auditoria, reaplicação |

As provas de locks usam PostgreSQL 17 real, conexões independentes, barreiras e espera
observada em pg_stat_activity. Redis 7.4 é exclusivo de teste. Captura de callbacks não
é usada como única prova de entrega após commit: existem testes com transações reais.

## Validações reais da entrega inicial

Ambiente local: Windows, Python 3.11.1, serviços Docker dedicados
`neg19-test-postgres` (55419) e `neg19-test-redis` (56419), banco de teste criado pelo
pytest-django e Redis /15. Usou-se 127.0.0.1 para evitar resolução lenta de localhost.

| Comando | Resultado |
| --- | --- |
| `uv sync --locked` | Aprovado |
| `uv run python manage.py check` | Aprovado |
| `uv run python manage.py makemigrations --check --dry-run` | Nenhuma alteração pendente |
| `uv run python manage.py spectacular --validate --fail-on-warn` | Aprovado, sem warnings |
| `uv run pytest tests/unit` | 266 aprovados |
| `uv run pytest tests/integration` | 351 aprovados na execução isolada; 354 testes de integração aprovados na suíte completa final |
| `uv run pytest --cov=src --cov-branch` | 620 aprovados (266 unitários + 354 integração), cobertura global 96% |
| `uv run ruff check .` | Aprovado |
| `uv run ruff format --check .` | Aprovado |
| `uv run mypy src` | Aprovado, 148 arquivos |
| `uv run pre-commit run --all-files` | Aprovado |
| `docker compose up --build --wait` | Aprovado, serviços saudáveis |
| `docker compose exec api python manage.py migrate` duas vezes | Aprovado; segunda execução sem alterações |
| `docker compose exec api python manage.py check` | Aprovado |

Foram adicionados **119 testes** em relação aos 501 do baseline: 38 unitários e
81 de integração. A execução completa final levou 136,85 segundos, sem falhas ou skips.
Cobertura combinada: **96%**; linhas: 2077/2148 (96,69%); branches: 329/354 (92,94%).
O relatório XML está em `coverage.xml` (artefato local, ignorado pelo Git).

[PR #11](https://github.com/Lisbooa16/negocia-ai/pull/11), em rascunho, sem merge.
[CI da implementação](https://github.com/Lisbooa16/negocia-ai/actions/runs/48195971310)
no commit `47be94843a3b554910da029341b724472c93b14e`: **Fast quality checks**,
**Backend Validation** e **Docker Smoke Test** aprovados. A atualização posterior
altera somente este relatório; os checks do PR mostram também sua execução final.
As falhas intermediárias de testes foram corrigidas sem remover testes anteriores ou
enfraquecer Ruff/Mypy/pre-commit. O teste anterior de migration foi adaptado apenas
para restaurar todas as migrations leaf no teardown, incluindo as novas tabelas.

## Arquivos e limites operacionais

Novos arquivos: domínio Invitation; ports e use cases de convites/alteração de
Membership; adapters de persistência e quotas; serializers/views/URLs de gerenciamento;
configuração compartilhada de email/convites; migrations identity/audit 0003; testes
unitários e cinco módulos de integração; este relatório e ADR-009.

Modificados: User/Membership e autorização com locks; catálogos/metadata/service de
auditoria; handler HTTP e adapters para ações explícitas; settings base/local/test/
production; URLs; `.env.example`, README e restauração de migrations no teste legado.
Nenhuma migration histórica, dependência, workflow ou configuração de qualidade foi
enfraquecida. Nenhum merge automático integra a entrega.

Não há garantia de entrega SMTP, outbox ou worker. Queda entre commit/callback e timeout
ambíguo exigem investigação/reemissão. Backend console imprime o segredo e é restrito
ao desenvolvimento local; produção exige SMTP com timeout finito. Os testes usam
locmem e falhas controladas, sem comprovar entrega por provedor SMTP real.

Email internacional não é suportado nesta política. Timing e recebimento de email
continuam sendo canais residuais. Quotas compartilhadas podem negar tentativas
legítimas temporariamente. Acesso ORM/SQL privilegiado contorna garantias normais;
futura desativação global de User deverá preservar Managers em todos os tenants.
O ADR documenta essas decisões e o README contém configuração, procedimentos e exemplos.

### Relação exata de arquivos

- `.env.example`
- `README.md`
- `docs/NEG-19-entrega.md`
- `docs/adr/ADR-009-tenant-membership-management-and-invitation-onboarding.md`
- `src/config/settings/base.py`
- `src/config/settings/invitations.py`
- `src/config/settings/local.py`
- `src/config/settings/production.py`
- `src/config/settings/test.py`
- `src/config/urls.py`
- `src/modules/audit/domain/enums.py`
- `src/modules/audit/domain/metadata.py`
- `src/modules/audit/infrastructure/django/migrations/0003_remove_auditevent_audit_valid_result_and_more.py`
- `src/modules/audit/infrastructure/service.py`
- `src/modules/identity/application/ports/invitations.py`
- `src/modules/identity/application/ports/membership_management.py`
- `src/modules/identity/application/use_cases/accept_invitation.py`
- `src/modules/identity/application/use_cases/create_invitation.py`
- `src/modules/identity/application/use_cases/update_membership.py`
- `src/modules/identity/domain/entities.py`
- `src/modules/identity/domain/exceptions.py`
- `src/modules/identity/domain/invitations.py`
- `src/modules/identity/infrastructure/django/migrations/0003_invitation_user_identity_email_unique_and_more.py`
- `src/modules/identity/infrastructure/django/models.py`
- `src/modules/identity/infrastructure/repositories/invitations.py`
- `src/modules/identity/infrastructure/repositories/membership_management.py`
- `src/modules/identity/infrastructure/security/audit.py`
- `src/modules/identity/infrastructure/security/authorized_operation.py`
- `src/modules/identity/infrastructure/security/invitation_rate_limiter.py`
- `src/modules/identity/interfaces/api/errors.py`
- `src/modules/identity/interfaces/api/management_serializers.py`
- `src/modules/identity/interfaces/api/management_urls.py`
- `src/modules/identity/interfaces/api/management_views.py`
- `src/modules/identity/interfaces/api/urls.py`
- `src/modules/identity/interfaces/api/views.py`
- `src/modules/tenancy/interfaces/api/views.py`
- `tests/integration/identity/test_invitation_limits.py`
- `tests/integration/identity/test_management_api.py`
- `tests/integration/identity/test_management_concurrency.py`
- `tests/integration/identity/test_migrations.py`
- `tests/integration/identity/test_onboarding_migrations.py`
- `tests/integration/identity/test_onboarding_transactions.py`
- `tests/unit/identity/test_management.py`


## Correções do code review do PR #11

- P2 — Falha SMTP agora gera `invitation.delivery_failed` com `FAILURE` e
  `DELIVERY_UNAVAILABLE`. Esse evento é obrigatório na mesma transação da revogação;
  falha em qualquer uma das duas gravações reverte toda a compensação. Eventos ligados
  ao callback preservam a correlação original mesmo após o encerramento do contexto HTTP.
- P2 — Emissão e aceite limitados geram `DENIED/RATE_LIMITED`; Redis indisponível gera
  `FAILURE/RATE_LIMITER_UNAVAILABLE`. A emissão preserva o contexto pré-autorizado da
  tentativa separadamente do contexto de mutação sob locks. Aceites sem credencial
  validada ficam globais, preservando o ator autenticado quando conhecido. Falha da
  auditoria continua sem liberar as operações bloqueadas; segredos não entram no evento.
- P3 — Somente violações únicas esperadas de email, username e Membership são tratadas
  como convite inválido, usando o diagnóstico do driver conforme NEG-16. Outros
  IntegrityErrors propagam no adapter e recebem 503 sanitizado na fronteira HTTP, com
  evento de falha de persistência. Não se retornam mensagens SQL nem falsas negações.

A migration audit 0004 evolui os motivos e combinações permitidas; nenhuma migration
histórica ou evento histórico foi reescrito. Novos testes cobrem catálogos no domínio e
no banco, falhas obrigatórias da compensação, 429/503 reais, indisponibilidade da própria
trilha, contexto/ator, correlação e conflitos de integridade esperados/inesperados.

Validação local da revisão: **647 testes aprovados com cobertura global de 96%**,
mais o último teste de contexto autenticado aprovado isoladamente após ser acrescentado.
A suíte final contém **648 testes** (275 unitários e 373 de integração), com **28 novos
casos de regressão** nesta revisão. Ruff, formato, pre-commit, Mypy (149 arquivos), check,
OpenAPI e ausência de migrations pendentes aprovados. A migration 0004 foi aplicada no
PostgreSQL do Compose e executada novamente sem alterações; check do container aprovado.
Os checks remotos da revisão estão disponíveis no [PR #11](https://github.com/Lisbooa16/negocia-ai/pull/11).

Arquivos adicionais da revisão:
- `src/modules/audit/infrastructure/django/migrations/0004_remove_auditevent_audit_valid_result_and_more.py`
- `tests/unit/audit/test_invitation_results.py`
- `tests/integration/identity/test_review_audit.py`
