# NEG-6 — Correções da revisão da PR #25

Data: 13/12/2026. Base local: `71c8cbb`. Branch exclusiva:
`feature/NEG-6-negotiation-engine`. Sem push, merge, consulta de CI ou alteração Jira.

## Processamento e consistência

COUNTER captura uma resolução imutável do Pricing Engine na primeira transação
Tenant-first, libera todos os locks e calcula em autocommit. Uma segunda transação
repete autenticação e visibilidade NEG-25, elegibilidade/gate NEG-46, leitura
consistente Debt/último saldo, resolução da política, estado/versão da sessão,
ponteiro de revisão e consulta da chave idempotente. Compara todo o contexto
financeiro/data comercial e toda a política selecionada, ignorando somente as_of.
Mudanças descartam o cálculo com conflito ou motivo controlado; nenhum retry
silencioso. Comandos concorrentes iguais devolvem a revisão do vencedor; intenções
diferentes conflitam. Evento, revisão, projeção, chave e auditoria são atômicos.

O as_of financeiro continua sendo o da captura, inclusive na proveniência das
opções. O TTL parte desse instante e precisa continuar válido no commit. Não se
estende validade para compensar cálculo demorado. Relógio regressivo é rejeitado.
Chamadores com transação externa recebem `counter_requires_autocommit` (503), pois
savepoints não liberam locks; adapters futuros devem preservar autocommit.

`status()` delega à avaliação integral usada por `present()`. Geração inicial,
consulta, refresh e check usam os mesmos critérios, incluindo snapshot validado
pelo PricingValidator, termos, saldo, vencimento e calendário. INITIAL com nova
chave não reutiliza uma oferta STALE: exige refresh explícito. Replay continua
devolvendo a revisão original com validade atual.

## Rotação e retenção HMAC

Configuração em secret manager/ambiente, sem segredos no repositório:

- `NEGOTIATION_IDEMPOTENCY_HMAC_KEYS`: objeto JSON de versão para chave independente
  (mínimo 32 caracteres; usar material aleatório forte). IDs aceitos: ASCII
  alfanumérico, `_` e `-`, entre 1 e 32 caracteres.
- `NEGOTIATION_IDEMPOTENCY_HMAC_ACTIVE_VERSION`: versão do mapa para novos comandos.
- `NEGOTIATION_IDEMPOTENCY_HMAC_KEY`: chave legada para registros com versão null.
  Mapa vazio e versão ativa vazia mantêm compatibilidade de escrita legada durante
  a migração. Depois do rollout, configurar sempre o mapa e a versão ativa.

O campo append-only `NegotiationCommand.hmac_key_version` identifica a chave usada.
Registros existentes recebem null sem UPDATE do histórico. O digest legado mantém
a canonicalização anterior; o versionado inclui domínio `negocia-ai:counter` e
versão. A intenção inclui sessão, precondições, tetos em centavos e data opcional.
Somente digest/versão são persistidos; não há orçamento bruto, segredo em
snapshot/evento/audit, ou busca por tentativa de todas as chaves. Comparação de
digest usa `compare_digest`. Constraints impedem versão vazia/inválida e versão
em operação que não seja COUNTER; imutabilidade existente protege o campo novo.

Procedimento de rotação:

1. Aplicar migrations aditivas 0014/0015 e distribuir código compatível a todos os
   processos antes de ativar escrita versionada. Preservar a chave legada original.
2. Distribuir a chave nova sob um ID novo a todos os processos, conservando as
   anteriores. Nunca trocar o material associado a um ID já utilizado.
3. Somente então mudar a versão ativa. Deploy gradual pode escrever versões
   diferentes, desde que todos os processos tenham ambas para leitura/replay.
4. Conferir replay de comandos legados e de cada versão anterior, inclusive
   resultado sem oferta viável, oferta superseded, expirada e sessão terminal.

Na primeira adoção do mapa versionado, manter os gates fechados até todos os
processos carregarem mapa e versão ativa válidos; mapa não vazio sem versão ativa
é configuração inválida. Nas rotações seguintes, pré-distribuir a chave nova
mantendo a versão ativa anterior, e somente depois trocar a versão ativa.

Conservar cada chave enquanto houver comando que a referencie ou backup
restaurável com esses comandos. TTL da sessão/oferta não é prazo de idempotência.
Não existe purge autorizado nesta entrega: a retenção das chaves históricas é
indefinida até existir política de eliminação auditada dos comandos e backups.
Não reverter a migration que remove a versão após haver escrita versionada, pois
isso perderia a seleção da chave; rollback de aplicação deve preservar o schema
e usar código compatível. Chave histórica indisponível falha fechada com 503,
preservando o comando e impedindo nova execução. Não há rehash sem orçamento bruto.

## Benchmark local P1

Python 3.11.1, PostgreSQL 17, Redis 7.4, Windows, dados sintéticos. Mesmo teste
`test_counter_benchmark.py`, três amostras por versão, serviços locais dedicados.
Baseline executou o arquivo offers.py do HEAD original e restaurou o arquivo de
trabalho em finally. Sem mudar branch ou fórmulas financeiras.

Caso: R$ 5.000, mensal R$ 200, entrada zero, até 12 parcelas, máximo 60%.
Ambas versões: 52%, 12 × R$ 200, 5.201 descontos e 57.211 pares. Cronometragem
observa a aquisição real de `Tenant ... FOR UPDATE` até commit, incluindo a cadeia
de credenciais e as consultas sob lock. Espera para adquirir lock fica fora da
retenção; o tempo total inclui o fluxo inteiro. Cálculo tem cronômetro separado.

| Versão/amostra | Total (s) | Cálculo (s) | Soma da retenção (s) | Maior retenção contínua (s) | Transações |
| --- | ---: | ---: | ---: | ---: | ---: |
| Antes 1 | 0,713509 | 0,590426 | 0,707638 | 0,707638 | 1 |
| Antes 2 | 1,179439 | 1,050685 | 1,173108 | 1,173108 | 1 |
| Antes 3 | 0,741712 | 0,605502 | 0,735586 | 0,735586 | 1 |
| Depois 1 | 0,868246 | 0,687214 | 0,170677 | 0,111934 | 2 |
| Depois 2 | 0,788697 | 0,601147 | 0,174914 | 0,113347 | 2 |
| Depois 3 | 0,909586 | 0,694286 | 0,202349 | 0,124859 | 2 |

Medianas: retenção total 0,735586 → 0,174914 s (−76,22%); maior retenção contínua
0,735586 → 0,113347 s (−84,59%). Total 0,741712 → 0,868246 s; cálculo
0,605502 → 0,687214 s. A dupla revalidação tem custo e a medição é variável;
não há alegação de redução do tempo de cálculo ou SLA. O benchmark confirmou
autocommit=False durante cálculo antes e True depois. A correção reduz bloqueio,
sem alterar a busca financeira.

## Critérios NEG-38 a NEG-44

Descrições e critérios consultados diretamente no Jira, somente leitura, em
13/12/2026. Comparação abaixo é técnica; não marca cards como homologados ou Feito.

| Card | Implementação final e evidência local correspondente |
| --- | --- |
| NEG-38 | Sessão estável por dívida/customer, TTL absoluto, replay autenticado, índice parcial, FKs e gates preservados. `test_sessions`, `test_migrations`, testes de estados e integridade. |
| NEG-39 | Resolução compartilhada sem ator staff fictício; consistência Debt/snapshot, gate de acordo NONE/ACTIVE/UNAVAILABLE e revalidação no commit. `test_eligibility`, corridas ordenadas e `test_counter_snapshot`. Adapter real de acordos continua dependente de NEG-46. |
| NEG-40 | INITIAL determinística até duas opções, proveniência exata, snapshots imutáveis, auditoria/rollback, retorno por nova credencial. `test_offers`, `test_offer_failures`, `test_effective_validity` e testes financeiros. |
| NEG-41 | Tetos separados, precedência e limite da busca preservados; cálculo sem ORM/locks; HMAC versionado; contraproposta/replay/handoff atômicos. `test_counteroffers`, benchmark, `test_counter_snapshot`, `test_hmac_rotation` e `test_idempotency_keys`. |
| NEG-42 | Transições/versões/seq e estados reservados mantidos; nenhuma API de aceite/acordo. `test_session`, `test_negotiation_integrity`, `test_ordered_races`; novas corridas incluem dois cálculos simultâneos e intenção conflitante. |
| NEG-43 | Validade efetiva compartilhada, refresh explícito, as_of/TTL sem renovação por cálculo/replay. `test_offer_lifecycle`, `test_effective_validity`, expiração/data comercial/relógio durante cálculo. |
| NEG-44 | Linha do tempo existente, allowlist, escopo/roles, cursor e auditoria continuam preservados. `test_history`, `test_end_to_end`, `test_http_flow`; rollback de COUNTER não cria evento parcial ou duplicado. |

Concorrência: writers reais de saldo e publicação, close, revogação de grant e
verificação, suspensão, disable de política, gate ativo/indisponível e expiração.
Conexões independentes comprovam conclusão dos writers durante cálculo; corridas
ordenadas mantêm evidência `pg_stat_activity` de espera por lock no commit real.
Barrier força duas capturas antes de qualquer persistência para a mesma chave,
com intenções iguais/diferentes. Rollback de auditoria é exercitado no commit.
Testes que chamam COUNTER usam `django_db(transaction=True)`, permitindo commits
reais entre as duas fases. As asserções existentes foram preservadas; o helper das
corridas observa o commit final em vez de envolver o cálculo em uma atomic externa.

## Validação final

Execuções completas encerradas sem falhas, erros, skips ou avisos:

| Execução | Testes aprovados | Tempo | Linhas | Branches | Combinada |
| --- | ---: | ---: | ---: | ---: | ---: |
| HEAD original `71c8cbb` | 3.166 | 1.319,52 s | 8.480/8.734 (97,0918%) | 1.664/1.828 (91,0284%) | 96,0424% |
| Correções finais | 3.213 | 1.392,86 s | 8.541/8.791 (97,1562%) | 1.689/1.850 (91,2973%) | 96,1376% |

São 47 testes adicionais, sem regressão de cobertura: +0,0644 ponto percentual em
linhas, +0,2689 em branches e +0,0952 na combinada. O módulo novo
`infrastructure/idempotency.py` alcançou 22/22 linhas e 10/10 branches (100%).
Não se afirma cobertura integral de todos os ramos antigos de negociação.
O baseline de 2.975 testes e 97,4606%/93,4697% citado no relatório anterior pertence
à base anterior do épico; a comparação desta correção usa o HEAD real da branch,
executado novamente, sem reutilizar percentuais históricos.

Comando final: `uv run --locked pytest --reuse-db --cov=src --cov-branch
--cov-report=term-missing --cov-report=json:.git/review-evidence/coverage-final.json
--cov-report=xml:.git/review-evidence/coverage-final.xml
--junitxml=.git/review-evidence/tests-final.xml -q`.
Referência executada por Python 3.11.1 na cópia imutável criada com `git archive
HEAD`, usando o mesmo ambiente de dependências e cobertura. Execuções paralelas,
com bancos/Redis distintos; duração da suíte não é benchmark de performance.

Validações locais adicionais aprovadas:

- `uv sync --locked`.
- Ruff lint e `ruff format --check .`.
- `mypy src`: 400 arquivos sem erros.
- `manage.py check`: nenhum problema.
- `manage.py makemigrations --check --dry-run`: nenhuma alteração pendente.
- `manage.py spectacular --validate --fail-on-warn`: schema válido.
- `pre-commit run --all-files --show-diff-on-failure` e execução explícita nos
  arquivos novos, incluindo migrations e testes.
- Smoke Docker: build/Compose saudáveis, migrations e inicializador CPF repetidos,
  UID 10001, readiness/live 200; indisponibilidade real de cada dependência retorna
  readiness 503 mantendo live 200, e recuperação retorna readiness 200.
- Migration populada de comandos legados: upgrade/reverse/reapply duas vezes,
  replay preservado; SQL direto comprova constraint de versão e append-only.

Evidências locais preservadas em `.git/review-evidence/`: relatórios JUnit/JSON de
cobertura, logs das duas suítes, benchmarks antes/depois, `docker-smoke.json` e
`quality-final.json` com comando, saída e código de retorno de cada check. Hashes
normalizados de todos os arquivos Python testados foram conferidos após a
separação dos commits; o código final corresponde ao da suíte executada.
Nenhuma dessas evidências representa consulta ou aprovação de CI remoto.

Ambiente local usa `TEST_DATABASE_URL` e `TEST_REDIS_URL` em containers dedicados,
com PostgreSQL 17/Redis 7.4. A referência usa banco e Redis separados. Timeout SQL
local de 30 s evita cancelamento de DROP DATABASE durante teardown Windows; o
padrão de produção e as asserções de concorrência permanecem inalterados. A
primeira medição com timeout padrão de 2 s passou, mas deixou banco de teste
inválido no teardown; o banco dedicado foi recriado antes das execuções integrais.

## Commits locais de implementação

- `372cd41` — validade efetiva única e regressões dos quatro caminhos.
- `a6f11a2` — HMAC versionado, migrations, compatibilidade legada e rotação.
- `b10e8ef` — cálculo fora dos locks, revalidação, corridas e benchmark.

A documentação final é registrada em commit separado. Hooks pre-commit aprovados
em cada commit; nenhum push, merge ou operação de escrita no Jira.

## Limites operacionais

Os gates NEG-25/NEG-46 continuam fechados. Contrato público, consentimento, acordo
e pagamento não foram habilitados. Política geral de privacidade/retenção e fonte
real de acordos continuam pré-requisitos de piloto. O lookup futuro de acordos
precisa serializar pelo mesmo Tenant/debt e não executar rede sob locks.
CI e merge não foram consultados nem executados, conforme instrução desta tarefa;
o DoD de três jobs remotos verdes não é declarado atendido por validação local.
