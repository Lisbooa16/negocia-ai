# NEG-32 — Implementar resolução de conflitos entre políticas

Branch: `feat/NEG-32`. Baseline confirmado:
`dfc76421c4a3a94f19b949e8b466e281915b37af` (merge do NEG-31).
Validação local em 11/12/2026. Nenhum merge realizado.

## Implementação e arquivos

| Área | Arquivos |
| --- | --- |
| Domínio | `src/modules/policy/domain/policy_resolution.py`, `policy_resolver.py` |
| Application | `policy/application/ports/policy_resolution_repository.py`, `policy/application/use_cases/resolve_applicable_policy.py` |
| Infraestrutura | `policy/infrastructure/repositories/django_policy_resolution_repository.py` |
| RBAC | `identity/domain/permissions.py` |
| Auditoria | `audit/domain/enums.py`, `entities.py`, `audit/infrastructure/service.py`, `audit/infrastructure/django/models.py` |
| Migration | `audit/infrastructure/django/migrations/0014_policy_resolution_catalog.py` |
| Testes | `tests/unit/policy/test_resolution.py`, `tests/integration/policy/test_resolution.py`, `test_resolution_concurrency.py`, `test_resolution_audit_constraints.py` |
| Documentação | README, este relatório e ADR-021 |

Os caminhos sem prefixo nas linhas application/infraestrutura/RBAC/auditoria
pertencem a `src/modules/`. Os três arquivos de integração ficam em
`tests/integration/policy/`. A seleção do NEG-31 é reutilizada integralmente,
sem alteração de suas regras comerciais ou validações.

## Contratos e precedência

`PolicyResolver.resolve(candidates: PolicyCandidateSet) -> PolicyResolution`
é puro e O(n). Revalida a entrada e compara `(carteira específica, prioridade)`;
conta os empates da maior classificação, sem ordenação e sem desempate por ID.
Carteira 0 vence credor 1000. Duas carteiras 80 conflitam mesmo havendo credor 900.
Credores só são considerados quando não há candidatos de carteira. Empates
inferiores não bloqueiam um vencedor único superior. Termos idênticos de políticas
distintas continuam sendo conflito.

`PolicyResolution` é frozen/slotted, com status, contexto, selected e reason
validados. SELECTED preserva um único PolicyCandidate completo; suas versões,
termos, critérios, DiscountLimits e PaymentLimits não são combinados.
`resolution.context` contém IDs da dívida/tenant/credor/carteira, as_of,
business_date e balance_version; `resolution.selected` contém root, versão e scope.
Ausência e conflito não transportam candidato. Inelegibilidade preserva exatamente
o DebtIneligibilityReason do NEG-31, sem fabricar um contexto financeiro válido.

| Entrada | Saída | Auditoria obrigatória |
| --- | --- | --- |
| Vencedor único no melhor escopo/prioridade | SELECTED | SUCCESS / POLICY_VERSION |
| Conjunto vazio elegível | NO_APPLICABLE_POLICY | DENIED / DEBT |
| Dois ou mais candidatos no topo | POLICY_CONFLICT | DENIED / DEBT |
| Pré-condição financeira/relacional não atendida | DEBT_NOT_ELIGIBLE | DENIED / DEBT |
| Corrupção, indisponibilidade ou acesso negado | Exceção original | Nenhum resultado comercial |

Exemplo de fallback: carteira expirada ou com critérios incompatíveis não integra
o conjunto; credor compatível e vigente pode ser selecionado. Se há empate entre
carteiras candidatas, o credor nunca é alternativa. Publicação anterior não
ressurge quando a publicação atual não atende aos critérios ou expirou.

## Transação, autorização e auditoria

A entrada administrativa aceita somente TenantContext e debt_id:
`ResolveApplicablePolicy(repository).execute(context, debt_id)`.
A composição Django abre authorized_operation para `policy:resolve` (Manager e
Operator), chama FindApplicablePolicies dentro dessa fronteira, resolve e persiste
o evento mandatory antes de sair. A autorização aninhada do NEG-31 permanece;
o custo é fixo e seus locks persistem além da liberação do savepoint interno.
Tenant → User → Membership serializa os escritores relevantes sem novos locks
por candidato. Caller com transação externa controla o commit final.

Ator ausente, ConsumerContext, tenant suspenso, Membership revogada, staff ou
superuser sem Membership não passam pela composição. IDs da dívida são sempre
carregados no tenant autorizado antes de atribuir target. O snapshot conserva a
única captura do relógio comercial e a proteção temporal financeira do NEG-31.

O catálogo recebe policy.resolve e os motivos NO_APPLICABLE_POLICY,
POLICY_CONFLICT e DEBT_NOT_ELIGIBLE. SUCCESS aponta exatamente para o UUID da
versão vencedora, sem reason. DENIED aponta para a dívida comprovada e usa o
motivo correspondente. Não há SUCCESS para resultados negativos. Correlation ID
existente é preservado; sem escopo, a operação estabelece um único identificador.

O sanitizer e a metadata estrita existentes permanecem inalterados: apenas
source=INTERNAL. A extensão opcional de metadata foi avaliada e não adotada.
Limitação explícita: SUCCESS não persiste ligação direta com debt_id,
balance_version ou as_of. Esses dados permanecem no resultado autorizado;
consumidores futuros que precisem da proveniência persistida deverão estender
os contratos de forma tipada e restrita. Não se registram saldos, PII, nomes,
referências, prioridades comerciais, descontos, termos ou candidatos empatados.

Falha mandatory propaga AuditUnavailableError e não libera resolução. Falhas
financeiras, de histórico e banco não são convertidas em ausência de política.
Após rollback, falhas técnicas tentam FAILURE/PERSISTENCE_FAILURE sem afirmar
identidade, tenant ou target; falha secundária é tolerada preservando a exceção
original. Uma transação externa já quebrada não recebe tentativa de auditoria.

## Constraints, migrations e rollback

Migration aditiva 0014, sem editar migrations aplicadas. Atualiza catálogo e
`audit_valid_result`; adiciona `audit_policy_resolution_identity` e mantém
`audit_reason_presence`, `audit_valid_target` e `audit_valid_actor`.
Domínio e banco exigem STAFF verificado, tenant e target coerente nos resultados
comerciais. Novos motivos não são aceitos em outras ações.

Testes inserem eventos por ORM sem validação do domínio e verificam SQLSTATE
23514 e nome exato da constraint. Cobrem SUCCESS sem target/versão, reason em
SUCCESS, DENIED sem motivo, conflito com target de versão, ator/tenant ausentes,
reason em ação incompatível e FAILURE reivindicando recurso.
Upgrade populado preserva eventos legados; reverse/reapply usa banco compatível.
Compose aplicou todas as migrations em banco vazio e repetiu sem pendências.

Rollback da aplicação pode manter o catálogo ampliado. Downgrade da migration
pode ser incompatível com eventos novos e deve falhar em vez de apagar histórico.
Rollback externo remove o evento comercial não confirmado. Falha no commit não
libera resultado; nova tentativa pode concluir após recuperação.

## Testes e concorrência

38 novos testes unitários cobrem precedência, permutações, termos idênticos,
limites 0/1000, rejeições contraditórias, invariantes adulteradas, imutabilidade,
identidade exata do vencedor e preservação integral do snapshot.
Integrações cobrem persistência, RBAC, isolamento, dados reavaliados, fallback,
publicação, desabilitação, critérios, falhas, correlação e constraints.

Concorrência usa conexões PostgreSQL independentes, Events e pg_stat_activity,
sem depender apenas de sleeps. Duas ordens de commit são exercitadas para saldo,
publicação, desabilitação, credor, carteira, suspensão do tenant e revogação de
Membership. Regressões pausam o resolver após selecionar, antes da auditoria;
escritores de publicação/saldo permanecem bloqueados até commit/rollback.
O evento corresponde à versão selecionada. Falha mandatory libera os locks após
rollback e permite uma nova avaliação. Tenants distintos continuam independentes.

Os motivos NON_POSITIVE_BALANCE e UNSUPPORTED_CURRENCY são preservados e testados
no domínio; PostgreSQL normalmente impede OPEN com saldo não positivo e moeda
não BRL, portanto os novos testes de persistência não removem essas constraints
para fabricar estados proibidos.

## Medições reais

Amostra local no Windows, Python 3.11.1, PostgreSQL 17 e Redis 7.4 em Docker;
três versões por política, criação dos dados fora da medição. Query count inclui
savepoints, autorização externa/interna e INSERT obrigatório. Não é SLA.

| Políticas | Versões | Queries | Tempo local |
| --- | --- | --- | --- |
| 1 | 3 | 21 | 44,25 ms |
| 10 | 30 | 21 | 50,03 ms |
| 100 | 300 | 21 | 111,25 ms |

`test_query_count_is_constant_and_measure_real_latency` verifica que o número de
queries permanece constante. Limite de 1000, consulta em lote e histórico limitado
do NEG-31 permanecem intactos. O custo de serialização Tenant-first é preservado.

## Validações

- `uv sync --locked`: aprovado.
- `uv run python manage.py check`: sem problemas.
- `uv run python manage.py makemigrations --check --dry-run`: nenhuma alteração.
- `uv run python manage.py spectacular --validate --fail-on-warn`: aprovado.
- `uv run pytest tests/unit -q`: 1.193 aprovados (6,77 s).
- Suíte focada de integração: 72 aprovados (135,66 s), antes dos três testes
  adicionais de falha no commit, auditoria secundária e relógio único.
- `uv run pytest tests/integration -q --reuse-db`: EM_VALIDACAO_INTEGRACAO.
- `uv run pytest --cov=src --cov-branch --cov-report=term-missing`: EM_VALIDACAO_COBERTURA.
- `uv run ruff check .` e `uv run ruff format --check .`: aprovados.
- `uv run mypy src`: 341 arquivos, sem erros.
- `uv run pre-commit run --all-files`: aprovado; arquivos novos também verificados
  explicitamente com `--files` na entrega.
- Docker Compose isolado (`neg32`): build e healthchecks aprovados; migrations
  aplicadas duas vezes; chave sintética inicializada; ready=200; UID=10001.
- Smoke de indisponibilidade de dependências: não executado. A revisão automática
  de aprovação rejeitou o comando que pararia os contêineres locais, com o motivo
  “blocked by policy”. Os serviços permaneceram ativos; nenhuma aprovação foi
  solicitada ou presumida. Build, migrations repetidas e healthchecks saudáveis
  já haviam sido validados.

Uma execução intermediária de concorrência foi interrompida pela recriação do
PostgreSQL ao subir a API. Foi descartada e repetida com serviços estáveis; não
foi contabilizada como validação aprovada.

O CI do baseline `418f2b4` foi aprovado no
[run 48834269228](https://github.com/Lisbooa16/negocia-ai/actions/runs/48834269228).
Isso valida o baseline, não substitui a execução da correção P2 no novo SHA.
A correção é publicada no mesmo [PR #23](https://github.com/Lisbooa16/negocia-ai/pull/23),
sem merge. Jira não foi alterado.

## Correção P2 — auditoria de segurança da entrada interna

Review: [6303136106](https://github.com/Lisbooa16/negocia-ai/pull/23#pullrequestreview-6303136106).

O adapter agora captura AccessDeniedError, DebtNotFoundError,
InvalidTenantContextError e TenantContextRequiredError após a saída da fronteira
transacional. Usa AuditAction.ACCESS_DENIED e os motivos MEMBERSHIP_DENIED,
ROLE_DENIED, RESOURCE_NOT_FOUND_OR_OUT_OF_SCOPE e INVALID_CONTEXT. O Correlation ID
é preservado. Nenhuma identidade, tenant ou target é inferido do contexto do
caller ou debt_id. Dívida externa e inexistente continuam indistinguíveis.

Um helper best-effort verifica connection.needs_rollback antes de qualquer INSERT
e tolera falhas secundárias sem substituir a exceção original. Também atende às
falhas técnicas existentes; os quatro resultados comerciais conservam a auditoria
mandatory e não foram alterados. Não há nova migration ou alteração de catálogo.

A validação de contexto/ator do caso de uso passou para o port auditado e seu
adapter, antes de consultas de recursos. Assim, a chamada pública interna também
audita contexto inválido/ausente e ator ausente, mantendo validação, revalidação
RBAC e locks na fronteira responsável. Application continua sem imports Django.

Arquivos da correção: port e caso de uso de resolução; adapter Django;
`tests/unit/policy/test_resolution.py`; novo
`tests/integration/policy/test_resolution_security.py`; ampliação de
`test_resolution_concurrency.py`; ADR-021 e este relatório.

Regressões cobrem usuário externo e superuser sem Membership, membro inativo,
usuário desabilitado, tenant suspenso, role negada, dívida externa/inexistente,
contexto ausente/inválido/ConsumerContext, ator ausente, Correlation ID existente ou
criado pela operação, rollback anterior à auditoria, transação externa quebrada e
falha secundária de serviço/INSERT/writer inesperado. Revogação concorrente e
suspensão concorrente verificam evento access.denied sem claims indevidos com
conexões independentes e evidência de bloqueio PostgreSQL.

Validações P2: unitários 1.193 aprovados (8,93 s); integração focada 85 aprovados
(31,38 s); Mypy 341 arquivos sem erros; Ruff, Django check, OpenAPI e verificação de
migrations sem problemas. Integração integral e cobertura serão registradas abaixo
com seus resultados finais, sem presumir aprovação a partir do baseline.

## Limitações e Sprint 5

A resolução não é uma credencial permanente. Operações futuras NEG-39/40/41/43/46
precisam revalidar saldo, identidade, política e pré-condições no commit responsável
e preservar a identificação da versão em seus snapshots. Não há Pricing Engine,
Money VO, cálculo financeiro, elegibilidade definitiva, oferta, acordo, endpoint,
cache de vencedora ou tabela de resolução nesta entrega. A serialização por tenant
e a ausência de proveniência financeira adicional no audit genérico são decisões
explícitas, descritas no ADR-021.

Exemplos executáveis e composição interna:
[ADR-021](adr/ADR-021-policy-conflict-resolution.md#exemplos-executáveis).
