# NEG-7 — Correções da revisão da PR #26

Data: 13/12/2026. Base revisada: `5080165`. Branch local:
`feature/NEG-7-agreement-management`. Trabalho local, sem push, atualização de PR,
consulta de CI, merge ou alteração no Jira.

## Resultado por apontamento

| Apontamento | Resultado | Implementação e evidência |
| --- | --- | --- |
| P2 — Payload não objeto | Proteção explícita e regressões adicionadas | `AcceptView.post` verifica `type(data) is dict` antes de set/get. `test_accept_rejects_raw_nonobject_json_without_effects` envia JSON real null, lista de objetos, lista vazia, string, inteiro, decimal e booleanos: 400, no-store e nenhuma alteração comercial/sessão/evento. |
| P2 — Versão da regra perdida | Corrigido | `AgreementEvent.rule_version` recebe `TransitionEvidence.rule_version` na mesma transação da decisão. Constraint exige versão em BREACHED/CANCELLED; trigger append-only protege o campo. `test_rule_version_is_immutable_and_replayed_with_original_decision` cobre os quatro caminhos aplicáveis, mudança posterior da autoridade e SQL direto. |
| P2 — Cobertura de caminhos críticos | Testes comportamentais ampliados | Novos cenários de identidade forjada, auditoria obrigatória em termos/comprovante/replay, corrupção financeira/histórica, relógio regressivo, evidência/regra inválida e rejeição de comandos. Resultados consolidados abaixo. |
| P3 — Histórico carregado em Python | Corrigido quanto ao volume materializado | Agregação PostgreSQL retorna uma linha com duas contagens; índice `(tenant_id,debt_id,status)` atende o escopo. Estados desconhecidos/NULL, duplicidade e falha SQL continuam UNAVAILABLE. `test_lookup_detects_invalid_persisted_state_without_repair`, `test_lookup_detects_duplicates_even_if_uniqueness_was_bypassed` e benchmark com histórico real. |

O HTTP 500 do primeiro apontamento não foi reproduzido através da fronteira HTTP
original: `NegotiationView.initial` já rejeitava os payloads não objeto com 400.
A checagem local elimina a dependência dessa proteção herdada. Os novos testes
enviam `json.dumps(body)` como `application/json`, evitando que o cliente de testes
transforme null em um objeto vazio. Também verificam campos de objeto com UUID,
versão e hash inválidos, mantendo todos os registros comerciais inalterados.

## Histórico de regras e migration

Migration aditiva `agreements.0005_agreementevent_rule_version_and_more`:

- Adiciona UUID `rule_version`, nullable para criação e transições sem regra aplicável.
- Exige valor não nulo para eventos de quebra/cancelamento, inclusive SQL direto.
- Mantém os triggers append-only e todas as constraints anteriores.
- Adiciona `agr_debt_status_idx` para a consulta por tenant/dívida/estado.
- Impede reverse que descartaria versões já registradas, antes de desfazer o schema.

Eventos antigos não são reescritos, nem recebem a regra atualmente vigente como
backfill. Criação e estados sem regra aplicável conservam NULL. Se houver uma
decisão legada de quebra/cancelamento sem versão conhecida, o upgrade falha na
validação da constraint, sem alterar o histórico ou registrar a migration como
aplicada. Esse caso exige evidência e plano corretivo aprovados antes de deploy;
não existe reparo automático nem versão inventada.

Testes PostgreSQL verificam upgrade/reverse/reapply seguro com histórico populado,
bloqueio de reversão com regra registrada e bloqueio de upgrade de decisão legada
sem versão, preservando integralmente os registros anteriores. A limpeza desse
último cenário acontece somente na fixture descartável do banco de testes.

Quebra/cancelamento e demais transições financeiras continuam bloqueados na
composição padrão. As autoridades sintéticas existem somente nos testes. Não há
novo endpoint, pagamento, baixa financeira ou regra comercial padrão.

## Lookup e performance

O protocolo Tenant-first e a fronteira transacional foram preservados. A consulta
conta separadamente estados impeditivos e estados inválidos. Retorna ACTIVE para
um impeditivo, NONE somente para ausência confirmada, UNAVAILABLE para duplicidade,
estado inválido/NULL, ausência de transação ou erro SQL. O savepoint contém uma
falha de consulta sem quebrar a transação do chamador. Redis não participa da decisão.

O resultado materializado em Python é constante; o trabalho SQL ainda depende do
histórico e do plano escolhido. Não se afirma tempo constante, redução garantida
de latência ou capacidade de produção.

Comparação com o código real de lookup em `5080165`, carregado somente no experimento local, contra o adapter corrigido. Mesma dívida, histórico real, lock de tenant e savepoints equivalentes; 20 amostras por versão/caso.

| Acordos históricos da dívida | Linhas retornadas antes / depois | Queries antes / depois, com savepoints | Mediana antes (ms) | Mediana depois (ms) |
| ---: | --- | --- | ---: | ---: |
| 1 | 1 / 1 | 3 / 3 | 2.932 | 3.846 |
| 12 | 12 / 1 | 3 / 3 | 2.959 | 3.921 |
| 24 | 24 / 1 | 3 / 3 | 3.249 | 4.195 |

A agregação foi cerca de 0,9 ms mais lenta nessas bases pequenas. O ganho comprovado é a materialização de uma única linha em Python, sem trazer o histórico inteiro; não se declara ganho de latência. O trabalho SQL continua proporcional às linhas selecionadas e sujeito ao plano/carga. O EXPLAIN ANALYZE foi preservado sem forçar índice.

Evidências: `lookup-comparison.json`, `lookup-comparison.log` e `test_lookup_comparison_review.py`. O teste de regressão `test_lookup_aggregate_with_growing_real_history_and_tenant_scope` também produz `lookup-benchmark.json`. As fixtures e a autoridade de pagamentos desse experimento são exclusivamente sintéticas, em banco/Redis separados da suíte e do smoke.


## Validação local e cobertura

| Base | Testes aprovados | Falhas / erros / skips | Linhas | Branches | Combinada |
| --- | ---: | --- | ---: | ---: | ---: |
| NEG-6, referência local 398ce46 | 3213 | 0 / 0 / 0 | 97,1562% | 91,2973% | 96,1376% |
| NEG-7 anterior, 5080165 | 3389 | 0 / 0 / 0 | 97,0539% | 90,8275% | 95,9655% |
| Correções, acb909a | 3466 | 0 / 0 / 0 | 97,3812% | 92,1158% | 96,4616% |

São **77 testes adicionais** nesta revisão. As três métricas superam tanto o NEG-7 anterior quanto a referência NEG-6. Variação frente ao NEG-7, em pontos percentuais: linhas +0.3273, branches +1.2883, combinada +0.4961.

Agreements: **666/666 linhas (100,0000%) e 152/152 branches (100,0000%)**. Global: 9222/9470 linhas e 1846/2004 branches.

A execução completa terminou em 1.377,93 segundos (22min57s), sem falhas, erros,
skips ou avisos reportados. A duração local não representa desempenho de produção.

| Check | Resultado | Evidência |
| --- | --- | --- |
| `uv sync --locked` | Exit 0 | `.git/neg7-review/check-0.log` |
| `uv run ruff check .` | Exit 0 | `.git/neg7-review/check-1.log` |
| `uv run ruff format --check .` | Exit 0 | `.git/neg7-review/check-2.log` |
| `uv run mypy src` | Exit 0 | `.git/neg7-review/check-3.log` |
| `uv run python manage.py check --settings=config.settings.test` | Exit 0 | `.git/neg7-review/check-4.log` |
| `uv run python manage.py makemigrations --check --dry-run --settings=config.settings.test` | Exit 0 | `.git/neg7-review/check-5.log` |
| `uv run python manage.py spectacular --validate --fail-on-warn --settings=config.settings.test --file .git/neg7-review/schema.yml` | Exit 0 | `.git/neg7-review/check-6.log` |
| `uv run pre-commit run --all-files --show-diff-on-failure` | Exit 0 | `.git/neg7-review/check-7.log` |
| Regressão completa PostgreSQL/Redis, SQL e concorrência | Aprovada | `full-suite.log`, `tests-final.xml`, `coverage-final.json` |
| Histórico/migrations/replay/rollback de regras | Aprovados | `test_review_rule_history.py` e suíte completa |
| Docker build, banco novo, migrate repetido, check | Aprovados; UID 10001 | `docker-build.log`, `docker-build-result.json`, `docker-migrate.log` |
| Smoke e recuperação das dependências | Live 200; ready 503 isoladamente sem PostgreSQL/Redis, 200 após reconectar | `docker-smoke.json` |

Comando final: `uv run pytest --reuse-db --cov=src --cov-branch --cov-report=json:.git/neg7-review/coverage-final.json --cov-report=term-missing --junitxml=.git/neg7-review/tests-final.xml -q`. Hash semântico de 592 arquivos Python de src/tests conferido após a execução; Mypy verificou 427 arquivos.


A referência NEG-7 é o resultado local anterior preservado em
`.git/neg7-review/baseline-coverage.json` e `baseline-tests.xml`: código testado em
`1ba6b8e`, semanticamente equivalente a `5080165` (a diferença posterior era
documentação/comentário). Não é uma nova execução de baseline nesta rodada.
A referência NEG-6 foi executada anteriormente sobre `398ce46` e está no relatório
original. A regressão desta revisão é uma nova execução completa em PostgreSQL 17
e Redis 7.4 dedicados, com Python 3.11.1 e dados exclusivamente sintéticos.

Não foram removidos asserts, testes, arquivos relevantes, nem reduzidos thresholds
ou alteradas exclusões de cobertura. Não há skips novos para contornar falhas.
As novas verificações exercitam as fronteiras públicas e o banco real; a injeção
de falhas de auditoria serve para verificar rollback, não substitui os testes SQL
de constraints, imutabilidade ou concorrência.

As evidências desta rodada ficam em `.git/neg7-review/`, fora do versionamento.
O relatório original da entrega permanece como registro histórico; estes resultados
o complementam e substituem as métricas anteriores para a versão corrigida.

## Commits e limites

- `9388167` — `fix(agreements): [NEG-45] reject non-object acceptance payloads explicitly`.
- `acb909a` — `fix(agreements): [NEG-46][NEG-48] preserve rule history and aggregate lookup`:
  persistência/constraint de regra, proteção de reverse, agregação/indexação e testes críticos.
- Documentação e resultados finais em commit local separado, com SHA informado na entrega.

O acesso público NEG-25 permanece bloqueado. NEG-8 continua responsável por fatos
confiáveis de pagamento/conciliação; critérios de carência, quebra, cancelamento,
valores pagos e retenção ainda dependem de aprovação. Não se declara homologação
remota, validade jurídica do hash ou proteção contra administrador privilegiado
que desative constraints/triggers. Benchmarks pequenos não estabelecem SLA.

Ao concluir, a árvore rastreada é conferida limpa. Serviços Docker dedicados são
parados após a validação; os artefatos permanecem disponíveis localmente.
