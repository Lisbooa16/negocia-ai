# NEG-7 — Agreement Management

Este documento registra a entrega original até `5080165`. As correções da PR #26,
a nova regressão e o comparativo de cobertura estão no
[relatório de revisão](NEG-7-revisao-PR26.md).

Data: 13/12/2026. Base: `398ce46` (develop), incluindo `e0586ab` e correções da
PR #25. Branch local: `feature/NEG-7-agreement-management`. Jira consultado somente
para leitura: NEG-7 e NEG-45..49. Nenhum push, PR, merge, consulta de CI ou alteração
de card/sprint foi executado.

## Resultado e fronteiras

Implementados os contratos de aceite explícito, termos canônicos/hash, consentimento
append-only, formalização transacional/idempotente, cronograma imutável, histórico,
outbox durável, gate real de acordos, domínio/serviço interno de ciclo de vida e
comprovante JSON autorizado. NEG-45/46/47 compartilham uma única transação; não há
aceite definitivo isolado nem acordo válido sem parcelas/auditoria/outbox.

O acesso público continua bloqueado pelo NEG-25. Não há fonte operacional de
pagamentos nem de evidência para transições financeiras: o adapter padrão recusa
essas operações. As transições são exercitadas com autoridades sintéticas somente
nos testes. Carência, quebra, cancelamento e valores pagos exigem decisões aprovadas.
Não há gateway/Pix, webhook, conciliação, baixa, recomposição, IA, frontend, PDF,
assinatura digital, notificações ou broker novos. Entrega local não é homologação.

## Arquitetura e persistência

O módulo `src/modules/agreements/` separa domínio, ports, adapter Django e API.
São reutilizados ConsumerContext/NEG-25, store de autenticação, lock Tenant-first,
leitor de visibilidade da dívida, resolução de política, validade efetiva NEG-6,
PricingValidator, snapshot financeiro, entidades Money e aritmética exata, auditoria,
correlation ID, CSRF, quotas Redis e resposta private/no-store.

`AgreementTerms` é um contrato fechado v1 com representação determinística UTF-8,
Decimal em string, UUIDs/datas normalizados e SHA-256. O comando contém apenas
referências, precondições e aceite booleano estrito. A identidade, o canal PORTAL
e os dados financeiros são estabelecidos pelo servidor. O consentimento conserva
customer, verificação, sessão autenticada, UTC, termos/schema/hash e acordo, sem
guardar tokens, OTP, CPF, IP ou user-agent.

Modelos: Agreement, Consent, Installment, AgreementEvent, AgreementCommand,
TransitionCommand e OutboxEvent. Termos financeiros e cronograma são separados da
projeção de estado. Checks e triggers protegem identidade, valores finitos, estados,
versões, relógio e append-only. FKs compostas são validadas, RESTRICT e imediatas.
O índice parcial `agr_one_blocking_debt` impede duplicidade por tenant/debt em
PENDING_PAYMENT, ACTIVE ou OVERDUE, inclusive SQL direto.

A única exceção de diferimento é a verificação de completude entre tabelas no commit:
`agr_complete` confere consentimento apontado, origem, soma e igualdade de cada
pagamento, sessão formalizada, histórico, comando, auditoria e outbox. Ele também
rejeita sessão formalizada órfã e transição operacional incompleta. A justificativa,
ordem de locks e efeitos de reverse estão no [ADR-026](adr/ADR-026-atomic-agreement-management.md).

Alterações nos módulos anteriores são aditivas: catálogo de auditoria, duas
transições reservadas da negociação e composição do gate PostgreSQL real. O relógio
comercial da validade de ofertas passou a usar `BUSINESS_TIME_ZONE` central.
COMPLETED permanece indisponível; o cálculo de contrapropostas continua fora dos locks.

Migrations: agreements 0001–0004; negotiation 0016–0017; audit 0021. Aplicação em
banco novo é coberta pelo Docker e pelas suítes. Upgrade/reverse/reapply populado
usa sessões/opções/eventos NEG-6 e conserva os registros. Não reverter tabelas de
acordo após compromissos reais, nem o catálogo de auditoria após novos eventos;
rollback operacional deve preservar dados e schema.

## Idempotência e autorização histórica

Após reautenticar a cadeia atual sob Tenant-first, o replay consulta o comando
tenant/customer/debt/ACCEPT/key antes de exigir OPEN, oferta vigente ou sessão
operacional. A intenção inclui sessão/versão, revisão, opção, hash/schema e aceite.
Intenção divergente conflita; mesma intenção devolve o acordo original, sem repetir
efeitos comerciais, parcelas, consentimento, outbox ou versões. A leitura/replay
continua auditada. Revogação de credencial/verificação e tenant suspenso negam acesso.

Consultas históricas filtram tenant/customer autenticados e verificam a integridade
do consentimento/cronograma. Não usam o filtro OPEN das APIs de dívidas. Mudanças
de política, saldo, nome do credor ou estado não reconstroem o documento. UUID não
autoriza acesso; staff não recebe bypass nem identidade de consumidor fabricada.

## Contratos HTTP

Rotas sob `/api/v1/consumer/`:

| Método | Rota | Contrato |
| --- | --- | --- |
| GET | `negotiations/{session}/offers/{revision}/options/{option}/terms/` | Termos v1 apresentados e hash |
| POST | `negotiations/{session}/accept/` | CSRF, Idempotency-Key UUID; 201 novo, 200 replay |
| GET | `agreements/{agreement}/` | Estado/version separados do comprovante |
| GET | `agreements/{agreement}/receipt/` | Comprovante imutável JSON v1 |

O POST aceita exatamente expected_session_version, offer_revision_id, offer_option_id,
terms_schema_version, terms_hash e accepted=true. Rejeita booleanos como versões,
strings/números como consentimento, campos extras, finanças arbitrárias e payloads
não objeto. Erros sanitizados seguem 400/403/404/409/429/503 existentes. Não há
coleção nova ou paginação desnecessária, nem PATCH financeiro. OpenAPI foi atualizado.

## Evidências de validação

| Execução | Aprovados | Falhas/erros/skips | Linhas | Branches | Combinada |
| --- | ---: | --- | ---: | ---: | ---: |
| Baseline imutável 398ce46 | 3213 | 0 / 0 / 0 | 97,1562% | 91,2973% | 96,1376% |
| Final 1ba6b8e | 3389 | 0 / 0 / 0 | 97,0539% | 90,8275% | 95,9655% |

Foram acrescentados **176 testes**. Variação em pontos percentuais: linhas -0.1023, branches -0.4698, combinada -0.1721. Os thresholds/configurações não foram reduzidos; arquivos relevantes, asserts e testes anteriores foram preservados.

Contagens: baseline 8541/8791 linhas e 1689/1850 branches; final 9191/9470 linhas e 1822/2006 branches.

| Validação local | Resultado | Evidência |
| --- | --- | --- |
| `uv sync --locked` | Aprovada, exit 0 | `.git/neg7-evidence/check-0.log` |
| `uv run ruff check .` | Aprovada, exit 0 | `.git/neg7-evidence/check-1.log` |
| `uv run ruff format --check .` | Aprovada, exit 0 | `.git/neg7-evidence/check-2.log` |
| `uv run mypy src` | Aprovada, exit 0 | `.git/neg7-evidence/check-3.log` |
| `uv run python manage.py check --settings=config.settings.test` | Aprovada, exit 0 | `.git/neg7-evidence/check-4.log` |
| `uv run python manage.py makemigrations --check --dry-run --settings=config.settings.test` | Aprovada, exit 0 | `.git/neg7-evidence/check-5.log` |
| `uv run python manage.py spectacular --validate --fail-on-warn --settings=config.settings.test --file .git/neg7-evidence/openapi-final.yml` | Aprovada, exit 0 | `.git/neg7-evidence/check-6.log` |
| `uv run pre-commit run --all-files --show-diff-on-failure` | Aprovada, exit 0 | `.git/neg7-evidence/check-7.log` |
| PostgreSQL/Redis reais, integridade SQL, concorrência e end-to-end | Aprovados na suíte completa | `tests-committed.xml`, `suite-committed.log` |
| Upgrade populado/reverse/reapply duas vezes | Aprovado sem perda dos registros NEG-6 | `test_agreement_migrations.py` na suíte completa |
| Docker build/migrate/check e smoke | Aprovados; UID 10001, inicialização CPF e migrate repetidos | `docker-build.log`, `docker-migrate.log`, `docker-smoke.json` |

Docker: live/ready 200; PostgreSQL indisponível → live 200/ready 503; recuperação 200/200; Redis indisponível → live 200/ready 503; recuperação 200/200. A indisponibilidade foi isolada na rede do smoke, sem interromper os bancos das suítes.

Módulo agreements: 636/666 linhas (95,4955%), 129/154 branches (83,7662%). Mypy verificou 426 arquivos. Hashes semânticos dos 426 arquivos Python de src conferidos após os commits.

Duração observada: baseline 1.091,12 s; suíte final 1.226,56 s. Esses tempos não são benchmark de produção.

Execução final: `uv run pytest --reuse-db --cov=src --cov-branch --cov-report=json:.git/neg7-evidence/coverage-committed.json --cov-report=term-missing --junitxml=.git/neg7-evidence/tests-committed.xml -q`, com TEST_DATABASE_URL e TEST_REDIS_URL dedicados. Não há aprovação remota de CI.


As referências históricas de 3.213 testes e cobertura do NEG-6 não são reutilizadas
como baseline desta entrega. O baseline completo é executado no conteúdo imutável
de `398ce46` extraído com git archive, com banco/Redis próprios. A execução unitária
prévia passou em 1.525 testes. As execuções finais usam PostgreSQL 17, Redis 7.4 e
Python 3.11.1, somente dados sintéticos. Os arquivos de evidência ficam em
`.git/neg7-evidence/`; não são artefatos de CI nem parte do histórico remoto.

Execuções intermediárias rejeitadas não contam como aprovação: houve ajuste da
passagem de SQL PL/pgSQL ao driver, correção de lock de um escritor de teste,
separação de bancos entre suítes, correção do cenário de reverse da auditoria e
nomes de módulos de teste. O endpoint público nunca foi liberado. O hostname local
foi trocado por 127.0.0.1 após medir atraso de conexão IPv6; isso não altera produção.

## Performance e concorrência

As medições abrangem CASH, 12 parcelas sem entrada, 12 com entrada e 24 sem entrada.
R$5.000 com 52% produz R$2.400 e, no caso de 12 sem entrada, exatamente 12 × R$200.
Também há base sintética com dez acordos e histórico. Os tempos incluem overhead
local e concorrência com validações; não há SLA ou extrapolação para produção.

| Caso | Queries aceite / consulta / comprovante / replay / gate | Aceite (ms) | Lock tenant até commit (ms) |
| --- | --- | ---: | ---: |
| CASH, n=12, entrada 0% | 42 / 12 / 12 / 14 / 3 | 267.396 | 260.744 |
| INSTALLMENTS, n=12, entrada 0% | 42 / 12 / 12 / 14 / 3 | 324.811 | 318.068 |
| INSTALLMENTS, n=12, entrada 10% | 42 / 12 / 12 / 14 / 3 | 292.174 | 285.071 |
| INSTALLMENTS, n=24, entrada 0% | 42 / 12 / 12 / 14 / 3 | 331.415 | 324.804 |

Base de dez acordos: comprovante 12 queries/32.767 ms; replay 14 queries/36.467 ms; gate 3 queries/4.120 ms. EXPLAIN ANALYZE do gate observou Index Scan em `agr_tenant_unique` nessa base pequena; a existência do índice parcial é verificada nos testes de migrations/unicidade. Não se força plano nem se infere capacidade de produção.

O total de queries inclui autenticação, transação/savepoints e auditoria. A janela de lock é observada após aquisição do SELECT FOR UPDATE de Tenant até retorno do commit, incluindo triggers diferidos; não inclui espera para adquirir o lock. As corridas comprovam serialização, sem alegar latência representativa sob carga. Os resultados JSON estão em `benchmark-*.json` e `populated-benchmark.json`.


Corridas usam conexões independentes, threads, sincronização por eventos e observação
de espera PostgreSQL em `pg_stat_activity`. Cobrem mesma/diferente chave, credenciais
renovadas, saldo/publicação pelos serviços reais, suspensão/revogações, fechamento,
contraproposta e transições concorrentes. A expiração durante a persistência é
testada com relógio controlado, e não sleep como prova de corrida. A regressão
NEG-6 conserva seus testes de refresh, contraproposta e escritores ordenados.

## Critérios de aceite e homologação

As matrizes detalhadas por card relacionam critério, status, implementação, testes,
evidência e limite:

- [NEG-45 — Aceite explícito](NEG-45-entrega.md).
- [NEG-46 — Formalização](NEG-46-entrega.md).
- [NEG-47 — Cronograma](NEG-47-entrega.md).
- [NEG-48 — Ciclo de vida](NEG-48-entrega.md).
- [NEG-49 — Comprovante](NEG-49-entrega.md).

O domínio/serviço de transições e seus ports estão implementados. A ativação de
transições financeiras em produção permanece **bloqueada**, assim como operações
que dependem de regras comerciais não aprovadas. Os testes sintéticos não
homologam pagamentos, KYC, autoridade operacional nem validade jurídica.

## Revisão crítica e riscos residuais

Revisados TOCTOU, IDOR, tenant/customer, replay revogado, unicidade concorrente,
consentimento implícito/órfão, soma e precisão, snapshots históricos, rollback,
outbox, ordem de locks, relógio comercial, queries e bloqueio NEG-25. Os testes
exercitam omissão de componentes no commit e SQL direto, além de fault injection.

A cobertura global caiu 0,1023 ponto percentual em linhas, 0,4698 em branches e
0,1721 na combinada, embora as contagens absolutas exercitadas tenham aumentado.
O módulo novo tem 95,4955% de linhas e 83,7662% de branches; não se declara cobertura
integral de todos os caminhos de validação/falha. Não foram reduzidos thresholds
nem excluídos arquivos para alterar esses resultados.

Limites reais: serialização por tenant reduz throughput; base de benchmark é pequena;
não há RLS/WORM nem proteção absoluta contra administrador que desative triggers;
hash não é assinatura digital. A outbox ainda não tem dispatcher ou confirmação
externa: NEG-8 deve entregar fora dos locks e deduplicar consumidores. Autoridade
de pagamentos/conciliação, critérios de quebra/carência/cancelamento, valores pagos,
reconstituição e retenção jurídica continuam pendentes. Não há declaração de
conformidade LGPD integral. Homologação remota/CI não foi consultada por instrução.

## Commits locais

- `416d7ce` — `feat(agreements): [NEG-45] define explicit acceptance and canonical terms`:
  contratos, termos/hash e domínio puro com testes, sem aceite definitivo exposto.
- `e7e7e84` — `feat(agreements): [NEG-46][NEG-47][NEG-48][NEG-49] formalize agreements atomically`:
  persistência, constraints, formalização integrada ao cronograma, ciclo interno,
  outbox, gate, APIs e testes. Incrementos agrupados para não publicar fronteiras
  transacionais incompletas. Hooks executados sem --no-verify.
- `1ba6b8e` — `test(agreements): [NEG-7] cover complete workflows and ordered races`: fluxo COUNTER → termos → aceite → comprovante/outbox/replay, refresh e negociação concorrente com transição terminal.
- Documentação consolidada e evidências resumidas em commit local final separado.

A entrega encerra com a árvore rastreada limpa após o commit de documentação. Os artefatos de execução permanecem somente em `.git/neg7-evidence/`, fora do versionamento. O SHA do commit final de documentação é informado na resposta de entrega e pode ser consultado em `git log -1`.
