# NEG-26 — Atualizar saldos e status das dívidas

Data: 2026-12-10 (America/Sao_Paulo). Branch: `feat/NEG-26`.
Baseline: `725675a9d624bfe7a9eca72748ece399f61fac55`, confirmado em
`origin/develop` após fetch. Critérios consultados diretamente no Jira NEG-26.
Sem merge automático, publicação ou alteração do Jira.

## Implementação e decisões arquiteturais

O módulo debts permite atualizações administrativas versionadas por Managers e
consulta do histórico por Managers/Operators. Comando, resultado, página e snapshots
são tipados; domínio Python puro com dataclasses frozen/slots. UpdateDebtBalance
e ListBalanceVersions delegam a um port financeiro atômico, sem GenericRepository
ou escrita genérica de histórico. A entidade Debt mantém todos os vínculos e
atributos originais; dataclasses.replace altera apenas saldo, status, versão e
updated_at. MonetaryField mantém positive=True por padrão, permitindo zero no
parsing das atualizações que o admitem. Não há nova dependência.

A [ADR-013](adr/ADR-013-versioned-debt-balance-updates-and-idempotency.md) registra
máquina de estados, idempotência, locks, auditoria, constraints e limites.

## Máquina de estados

| Transição | Saldo | Motivos |
| --- | --- | --- |
| OPEN → OPEN | Positivo e diferente, aumento ou redução, sem limite pelo valor original | BALANCE_CORRECTION, CREDITOR_BALANCE_UPDATE |
| OPEN → SETTLED | Exatamente zero | SETTLEMENT_CONFIRMED |
| OPEN → CANCELLED | Derivado da dívida bloqueada e preservado | CREDITOR_CANCELLATION, INVALID_DEBT |

SETTLED/CANCELLED são terminais. Novas operações nesses estados retornam 409
invalid_transition. Replay válido continua permitido. Cancelamento rejeita saldo
no payload, inclusive null. Baixa é declaração administrativa, sem Payment ou
Agreement. Origens MANUAL/EXTERNAL são declaradas por Manager; EXTERNAL não
autentica integração externa. Recursos inativos continuam administrativos, sem
reativação, atualização em massa ou mudança de elegibilidade. Tenant suspenso
bloqueia atualização e histórico.

## Versionamento, idempotência e concorrência

V1 permanece intacta, INITIAL_REGISTRATION, campos anteriores e motivo nulos.
V2+ contém estado/saldo anteriores, motivo, ator e referência obrigatórios. Cada
alteração real cria exatamente um snapshot; não há escrita/exclusão de versões
anteriores pelos ports. A projeção atual deve coincidir com último snapshot em
versão, saldo, moeda e estado; divergência retorna 503 financial_state_unavailable
e alerta técnico sem valores. Não há reparação automática. Timestamps são UTC e
não regridem. expected_version é inteiro estrito em 1..2^63−1; overflow de incremento
é conflito controlado.

Unicidade PostgreSQL por debt_id/referência técnica persiste idempotência. A
intenção compara campos tipados, derivando expected_version de snapshot.version−1.
Valores monetários equivalentes são canonicalizados, sem hash extra. No
cancelamento, saldo não participa da intenção solicitada. Ator, correlation_id e
timestamp não participam. Outro Manager autorizado pode repetir uma operação,
preservando o ator original.

Após autorizar e bloquear Debt, o replay precede versão esperada e transição.
Replay retorna o snapshot original com 200, inclusive após versões posteriores
ou encerramento, sem regredir a projeção, atualizar timestamps ou duplicar evento.
Intenção divergente retorna 409 idempotency_conflict. Nova chave com versão antiga
retorna version_conflict. No-op retorna no_change após comparar expected_version;
não reserva chave. Somente operações confirmadas têm replay persistente.

authorized_operation mantém ordem Tenant → User → Membership → Debt e revalida
permissões sob locks até commit. O adapter também autoriza chamadas diretas e usa
os mesmos locks da composição HTTP externa. Não chama métodos privados de outros
repositories. Não depende da atividade de credor/carteira e não bloqueia recursos
intermediários imutáveis. Tenants distintos podem progredir independentemente.

## Constraints físicas e migrations

| Constraint | Garantia |
| --- | --- |
| balance_debt_version_unique | Uma versão por dívida, preservada |
| balance_debt_reference_unique | Uma operação confirmada por chave/dívida; NULL padrão para V1 |
| balance_source_valid | INITIAL_REGISTRATION, MANUAL ou EXTERNAL |
| balance_reason_valid | Motivo nulo inicial ou catálogo controlado |
| balance_previous_finite | Valor anterior finito, não negativo e dentro de Decimal(18,2) |
| balance_version_fields | V1 e campos nulos; V2+ com source e campos obrigatórios, estado anterior OPEN e saldo anterior positivo |
| balance_reason_status | Motivo compatível com estado final |
| balance_cancel_preserves | Cancelamento mantém saldo anterior |
| balance_update_changes | Nova versão OPEN representa mudança de saldo |

Checks preexistentes de saldo, moeda, estado, referência, ator e versão continuam.
IS NOT NULL explícito impede aceitação indevida por UNKNOWN nas combinações
obrigatórias. FKs compostas do NEG-22/23 permanecem validadas, incluindo
balance_tenant_debt_fk. Testes verificam nomes exatos e SQLSTATE, com dados válidos
nos campos independentes. As fixtures físicas NEG-23 foram adaptadas ao novo
catálogo e a V2 válida; suas garantias de FK e diagnóstico foram preservadas.

Debts migration 0006 adiciona campos/constraints; audit 0008 adiciona ação e
atualiza constraint de catálogo/resultado. Nenhuma migration histórica mudou.
Teste populado reverte/reaplica duas vezes antes de criar V2+, comparando V1,
Debt, Contract, Portfolio, Customer, CustomerCPFKey, Creditor, Tenant e AuditEvent.
A suíte anterior também verifica preservação de identidades, convites e sessões.
Aplicação em banco vazio e reaplicação idempotente integram a validação isolada.
Rollback de schema com V2+ pode perder campos ou falhar pela constraint antiga;
não é procedimento de rollback em produção. Usar correções progressivas.

## Endpoints, RBAC e OpenAPI

| Endpoint | Manager | Operator |
| --- | --- | --- |
| POST `/api/v1/tenants/{tenant_id}/debts/{debt_id}/balance-updates/` | debt:balance:update | Negado |
| GET `/api/v1/tenants/{tenant_id}/debts/{debt_id}/balance-versions/` | debt:history:read | debt:history:read |

Sessão e Membership ativa, User ativo e tenant ativo são obrigatórios. Staff e
superuser não têm bypass; mutação exige CSRF. IDs externos e inexistentes retornam
404 indistinguível. Histórico usa count/offset/limit/results, version DESC,
default 20, máximo 100 e offset não negativo. Limite/offset são aplicados no SQL.
Campos/filtros desconhecidos são rejeitados. Todas as respostas usam no-store/private
e correlation_id gerado pelo servidor. Nenhum dado pessoal do ator é exposto.

Atualização retorna `{replayed, snapshot}`, com 201 para criação e 200 para replay.
Montantes são strings com duas casas. Serializer estrito rejeita números JSON,
booleanos, float, expoente, NaN, Infinity, escala excessiva e campos imutáveis.
OpenAPI documenta regras, origens, motivos, permissões, CSRF, X-Correlation-ID,
replay, paginação e erros. Documentação restrita de produção permanece.

## Atomicidade, auditoria e erros

Snapshot, os quatro campos de Debt e exatamente um AuditEvent SUCCESS são
persistidos na mesma transação. Ação explícita request.audit_action é
debt.balance.update, target_type DEBT e target_id igual ao UUID da dívida. Evento
e logs não contêm montantes, payload, chave idempotente, referências ou CPF.
Conflitos de versão, chave, transição e no-op são mapeados explicitamente para o
AuditReason existente BUSINESS_RULE_VIOLATION; falhas técnicas usam
PERSISTENCE_FAILURE, após rollback e com contexto comprovado.

Erros controlados: invalid_payload 400; permission_denied 403; not_found 404;
version_conflict/idempotency_conflict/invalid_transition/no_change 409;
financial_state_unavailable/audit_unavailable/persistence_unavailable 503.
IntegrityError inesperado nunca é convertido indiscriminadamente em conflito.
Falhas de inserção de snapshot, atualização de projeção, auditoria ou transação
externa preservam exatamente o estado anterior e permitem reutilizar a chave.

## Testes e validações reais

Ambiente exclusivo: PostgreSQL 17 em `neg26-test-postgres`, porta 55426, banco
neg26_test; Redis 7.4 em `neg26-test-redis`, porta 56426, DB 15. Segredos de teste
sintéticos, sem substituição de configurações existentes. Compose usa projeto
independente `neg26-validation`, API em 58026 e volume próprio.

A execução separada final de integração usou banco `neg26_regression` e Redis
DB 14, sem compartilhar banco ou namespace Redis com a medição de cobertura.

| Comando/validação | Resultado real |
| --- | --- |
| `uv sync --locked` | Aprovado; lockfile preservado |
| `uv run python manage.py check` | Sem problemas |
| `uv run python manage.py makemigrations --check --dry-run` | No changes detected |
| `uv run python manage.py spectacular --validate --fail-on-warn` | Aprovado; schema gerado em arquivo temporário, sem warnings |
| `uv run pytest tests/unit` | 534 aprovados em 3,19s |
| `uv run pytest tests/integration` | 852 aprovados em 264,95s, sem warnings ou skips |
| `uv run pytest --cov=src --cov-branch --cov-report=term-missing` | 1.386 aprovados em 380,15s; 96% global; um aviso de teardown descrito abaixo |
| `uv run ruff check .` | Aprovado |
| `uv run ruff format --check .` | Aprovado |
| `uv run mypy src` | Sem erros em 228 arquivos |
| `uv run pre-commit run --all-files` | Todos os hooks aprovados |
| `uv run pre-commit run --files <arquivos novos>` | Hooks também aprovados nos arquivos ainda não rastreados |
| `git diff --check` | Sem erros de whitespace |
| Docker Compose isolado | config, build/up --wait, três serviços healthy, migrate duas vezes, âncora CPF, check e readiness HTTP 200 aprovados |
| Migration vazia/populada | Aplicação vazia e reverse/reapply populado aprovados; FKs compostas preservadas |

São 180 testes adicionais sobre o baseline de 1.206: 59 unitários e 121 de
integração. A regressão inicial encontrou uma fixture física NEG-23 que alterava
V1 para V2 sem os novos campos obrigatórios. A fixture foi corrigida para uma V2
válida; um reteste focado de 111 casos e as duas suítes completas finais passaram.

Cobertura global incluindo branches: 95,72%, exibida como **96%** pelo coverage.
Linhas: 3.822/3.961 (96,49%); branches: 584/642 (90,97%). Nenhum limite, configuração
de lint/type check ou job de CI foi reduzido. Os três jobs foram preservados;
GitHub Actions não foi disparado remotamente nesta entrega local.

Na execução com cobertura, pytest emitiu um PytestWarning ao remover o banco
descartável: o DROP DATABASE excedeu o statement_timeout de 2s do ambiente de
teste. O aviso ocorreu no teardown após os 1.386 testes aprovados, com exit code 0,
sem falha funcional ou perda de cobertura. Não houve aumento de timeout nem mudança
de configuração para ocultá-lo. As conexões já estavam encerradas; a remoção de
`test_neg26_test` foi concluída pelo cliente administrativo no container exclusivo.
A execução final separada das 852 integrações encerrou sem esse aviso. O relatório
NEG-23 já registrava ocorrência equivalente nesse ambiente.

O Compose temporário foi encerrado após os checks, preservando seu volume de
teste. Os containers exclusivos das suítes também foram parados ao final;
nenhum serviço ou configuração preexistente foi alterado.

Testes novos cobrem domínio sem serviços, precisão e imutabilidade, transições,
versões e overflow, canonicalização, replay após V3/baixa, outro ator autorizado,
conflitos, chave por dívida, RBAC, CSRF real, suspensão/revogação/rebaixamento,
IDOR, inatividade dos pais, SQL de paginação, cache, projeção divergente, falhas
injetadas, erros sanitizados, constraints e migrations populadas.

Concorrência usa conexões PostgreSQL independentes, Events/Barrier e observação
de pg_stat_activity.wait_event_type=Lock. Verifica as duas ordens de commit para
chaves diferentes/mesma versão, replay concorrente, intenções diferentes,
atualização versus baixa/cancelamento e mudanças de autorização. Testa tenant
independente confirmando enquanto o primeiro mantém transação aberta. Contagens
e target_id dos eventos SUCCESS são verificados diretamente no banco.

## Arquivos criados e modificados

Criados:

- `src/modules/debts/domain/balance_update.py`.
- `src/modules/debts/application/ports/balance_repository.py`.
- `src/modules/debts/application/use_cases/update_debt_balance.py`.
- `src/modules/debts/application/use_cases/list_balance_versions.py`.
- `src/modules/debts/infrastructure/repositories/django_balance_repository.py`.
- `src/modules/debts/interfaces/api/balance_serializers.py`.
- `src/modules/debts/interfaces/api/balance_views.py`.
- `src/modules/debts/infrastructure/django/migrations/0006_remove_debtbalanceversion_balance_source_valid_and_more.py`.
- `src/modules/audit/infrastructure/django/migrations/0008_remove_auditevent_audit_valid_result_and_more.py`.
- `tests/unit/debts/test_balance_update.py`.
- `tests/integration/debts/balance_helpers.py`.
- `tests/integration/debts/test_balance_api.py`.
- `tests/integration/debts/test_balance_concurrency.py`.
- `tests/integration/debts/test_balance_constraints.py`.
- `tests/integration/debts/test_balance_migrations.py`.
- `docs/adr/ADR-013-versioned-debt-balance-updates-and-idempotency.md`.
- `docs/NEG-26-entrega.md`.

Modificados:

- `src/modules/debts/domain/balance_version.py`, `debt.py`, `exceptions.py`.
- `src/modules/debts/infrastructure/django/models.py`.
- `src/modules/debts/interfaces/api/financial_fields.py`, `urls.py`.
- `src/modules/identity/domain/permissions.py`.
- `src/modules/identity/interfaces/api/errors.py`.
- `src/modules/audit/domain/enums.py`.
- `tests/integration/debts/test_financial_constraints.py`.
- `README.md`.

## Limitações e preparação para NEG-24

Sem pagamentos, juros, acordos, estornos, reabertura, frontend, CSV, webhooks,
Celery, RLS ou triggers. SQL privilegiado pode alterar histórico ou projeção;
append-only cobre os fluxos normais. PostgreSQL numeric pode arredondar input SQL
com escala excessiva antes dos checks; aplicação rejeita antes de persistir.
Locks por tenant limitam throughput; offsets profundos e páginas sob inserção
concorrente mantêm as limitações conhecidas. Referência técnica não detecta
semântica de dados pessoais fornecidos indevidamente pelo chamador.

NEG-24 poderá reutilizar comando validado e port atômico com ator autorizado,
chaves técnicas determinísticas e expected_version explícita. Importação não
deverá restaurar saldos pela porta de cadastro nem contornar estados terminais.
EXTERNAL não substitui autenticação de integração. NEG-39/NEG-46 deverão compor
os mesmos contratos de histórico, projeção, versão e auditoria. Os três jobs de
CI, Ruff, Mypy, pre-commit e o mecanismo criptográfico de CPF permanecem intactos.

## Follow-up do review do PR #15 — P3

O construtor de DebtBalanceVersion agora exige explicitamente status OPEN em
version=1, além de INITIAL_REGISTRATION e dos campos anteriores nulos. Isso fecha
a construção direta de snapshots iniciais SETTLED/zero ou CANCELLED, mesmo sem
passar pela factory initial(). O cadastro normal e as transições V2+ permanecem
com seus contratos anteriores.

A migration aditiva `0007_initial_balance_snapshot_open.py` reforça a constraint
`balance_version_fields`, sem modificar migrations históricas ou reescrever dados.
V1 inválida preexistente interrompe a validação da migration; não há reparo
financeiro automático. Testes verificam rejeição no domínio e PostgreSQL, nome
exato da constraint e persistência intacta após rejeição. Reverse/reapply também
preserva V1 OPEN e snapshots V2 SETTLED/CANCELLED existentes.

Arquivos alterados neste follow-up: domínio `balance_version.py`, modelos Django,
testes `test_balance_update.py`, `test_balance_constraints.py` e
`test_balance_migrations.py`, esta entrega e ADR-013. Criada apenas a migration
0007. A sugestão futura sobre autorização duplicada não integra esta correção.

Validações do follow-up:

- `uv run pytest tests/unit tests/integration/debts --tb=short -q`: **999 testes
  aprovados em 149,34s**, sem warnings ou skips, com PostgreSQL 17 e Redis 7.4
  exclusivos de teste. Inclui oito regressões adicionais deste P3.
- Django check, makemigrations --check --dry-run e OpenAPI --validate
  --fail-on-warn: aprovados.
- Ruff, formatação, Mypy (229 arquivos), pre-commit (incluindo a nova migration)
  e git diff --check: aprovados.

A cobertura e a execução global registradas acima correspondem à entrega
original. Neste ajuste foram reexecutados todos os unitários e as integrações
do módulo debts; a cobertura global não foi medida novamente. Os containers
exclusivos foram parados ao concluir a validação.
