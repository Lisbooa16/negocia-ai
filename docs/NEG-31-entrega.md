# NEG-31 — Implementar regras por atraso, carteira e valor

Branch: `feat/NEG-31`. Base: develop `9573b2f5a9c0ede2b3a58c5cc6f009ffcf121fc4`.
PR #21 já integrado em 11/12/2026. O workflow do NEG-30
[48804571272](https://github.com/Lisbooa16/negocia-ai/actions/runs/48804571272)
aprovou Fast quality checks, Backend Validation e Docker Smoke Test.
Baseline extraído do log de Backend Validation: 2.454 testes aprovados,
96% de cobertura, 262,39 segundos no runner do GitHub.

## Implementação e arquivos

| Área | Arquivos criados/modificados |
| --- | --- |
| Domínio | `selection_context.py`, `policy_candidate.py`, `policy_matching.py`; evolução de `selection_criteria.py` |
| Application | port `policy_candidate_repository.py`; caso de uso `find_applicable_policies.py` |
| Infrastructure | `django_policy_candidate_repository.py`; `policy_history.py` compartilhado com `django_policy_repository.py` |
| Identidade | `identity/domain/permissions.py`: `policy:candidates:read` para Manager e Operator |
| Testes | unitários em `test_candidates.py`; integrações em `candidate_helpers.py`, `test_candidates.py`, `test_candidate_concurrency.py`, `test_candidate_integrity.py`, `test_candidate_financial_clock.py` |
| Documentação | README, este relatório e ADR-020 |

Os caminhos de domínio/application/infrastructure pertencem a `src/modules/policy/`;
os testes ficam em `tests/unit/policy/` e `tests/integration/policy/`.

Contrato: `FindApplicablePolicies(repository).execute(context, debt_id)`.
PolicySelectionContext imutável contém tenant, dívida, credor, carteira, saldo
vigente, BRL, versão financeira, vencimento, data comercial e instante UTC;
atraso é derivado. Saldo não aparece no repr. PolicyCandidate preserva root,
versão, scope, prioridade, terms e criteria tipados. PolicyCandidateSet usa tuple,
valida unicidade e coerência com o contexto e diferencia FOUND,
NO_APPLICABLE_POLICY e DEBT_NOT_ELIGIBLE com razão enumerada.
No último caso, context=None evita representar saldo zero como contexto positivo.

Autorização é revalidada sob locks Tenant → User → Membership, retidos até o
resultado; staff/superuser sem Membership e ConsumerContext são rejeitados.
Dívida é consultada dentro do tenant com relações carregadas em conjunto.
Cadeia relacional e último snapshot são validados antes das pré-condições.
Inconsistências financeiras e históricas geram erro sanitizado, sem resultado parcial.

Um relógio UTC injetável governa toda a seleção; a data comercial deriva da
configuração America/Sao_Paulo. Dias de atraso usam datas e dias corridos.
Publicação iniciada mais recente é selecionada antes da expiração e do matching.
Todos os limites são inclusivos; None é ilimitado. Não há ressurgimento de versões
antigas, resolução por prioridade ou preferência por carteira.

## SQL, limite e concorrência

Roots enabled do tenant/credor e carteira exata ou geral recebem duas subqueries:
latest_version_id e publicação mais recente iniciada. LIMIT 1001 detecta excesso
de 1000 políticas relevantes antes de hidratar versões. Duas consultas com LAG
particionado por root preservam validação de cronologia e publicação do NEG-28.
Uma consulta por IDs hidrata até duas versões por política. Matching final é puro.
Não há histórico ilimitado em Python, autorização por candidato ou truncamento.
Índices existentes são reutilizados; nenhuma migration ou tabela nova.

Testes de consultas com 1, 10 e 100 políticas, cada uma com três versões,
verificam quantidade constante de queries e uma única consulta de hidratação.
O custo SQL aumenta com o volume; não se promete tempo constante.

| Políticas / versões | Queries | Antes do P2 | Após o P2 |
| --- | --- | --- | --- |
| 1 / 3 | 13 | 34,16 ms | 43,48 ms |
| 10 / 30 | 13 | 39,00 ms | 34,82 ms |
| 100 / 300 | 13 | 106,39 ms | 89,32 ms |

Medição real com CaptureQueriesContext e perf_counter, uma amostra por tamanho
em cada execução. Na primeira havia outras suítes usando bancos independentes no
mesmo servidor local; a segunda ocorreu após o P2 sem essas suítes concorrentes.
Esses tempos não são SLA nem critério de aprovação no CI. As 13 consultas incluem
controle transacional, autorização, locks e validações, além da seleção comercial.
O teste exige uma única consulta de hidratação e quantidade constante de queries.
Os 12 testes adicionais de integridade e esse benchmark passaram juntos (13 casos,
19,13 s). Nessa execução isolada houve PytestWarning de statement timeout ao
remover o banco de testes; não houve falha de assertion ou erro durante a seleção.
A repetição após o P2 passou em 2,14 s sem avisos, preservando as 13 queries.

Quinze testes de concorrência já aprovados em PostgreSQL real usam conexões
independentes, Events e evidência de espera em pg_stat_activity. Cobrem ambas as
ordens de commit contra atualização financeira, publicação, desabilitação,
inativação de credor/carteira, suspensão de tenant e revogação de Membership;
um teste confirma independência entre tenants.

## Validações locais completas anteriores ao ajuste P2

Python 3.11.1, PostgreSQL 17.12 e Redis 7.4.12 reais, em Compose exclusivo.
Integração e cobertura usam bancos distintos e Redis lógico 15/14; portas locais
55431/56331. Smoke do Compose usa outro projeto, outro banco e API na porta 58031.
Credenciais e chave usadas são sintéticas e exclusivas dos testes.

| Comando | Resultado |
| --- | --- |
| `uv sync --locked` | aprovado |
| `uv run python manage.py check` | sem problemas |
| `uv run python manage.py makemigrations --check --dry-run` | nenhuma alteração |
| `uv run python manage.py spectacular --validate --fail-on-warn` | aprovado |
| `uv run pytest tests/unit` | 1.155 aprovados |
| `uv run pytest tests/integration` | 1.431 aprovados em 589,96 s |
| `uv run pytest --cov=src --cov-branch --cov-report=term-missing` | 2.586 aprovados em 819,05 s; cobertura global com branches 96% |
| `uv run ruff check .` | aprovado |
| `uv run ruff format --check .` | 481 arquivos formatados antes do P2 |
| `uv run mypy src` | 335 arquivos sem erros |
| `uv run pre-commit run --all-files` | aprovado |

Smoke: build e healthchecks aprovados; migrations executadas duas vezes;
inicialização da chave executada duas vezes; readiness 200; processo UID 10001.
A revisão automática bloqueou o comando de interrupção temporária dos serviços
para verificar outages; essa etapa não foi executada. Os três jobs existentes de
CI permanecem preservados. O commit de implementação `672ee3f` aprovou os três
jobs no [workflow 48811377355](https://github.com/Lisbooa16/negocia-ai/actions/runs/48811377355),
incluindo o teste de outages no runner Linux. Backend Validation confirmou
2.586 testes aprovados em 204,47 s e 96% de cobertura global com branches.
PR de revisão: [#22](https://github.com/Lisbooa16/negocia-ai/pull/22). A implementação
inicial adicionou 132 casos: 64 unitários e 68 integrações, totalizando 2.586 testes.

As primeiras execuções completas locais foram interrompidas para corrigir o
endereço dos serviços: `localhost` levou 2.063,24 ms para um Redis PING neste
Windows, enquanto `127.0.0.1` levou 10,35 ms. As execuções definitivas usam IPv4
explícito, bancos separados e as mesmas imagens/configurações de serviços.
Os comandos finais acrescentam `--reuse-db --create-db` para recriar os bancos
de testes retidos, sem afetar bancos de desenvolvimento.

## Revisão P2 — consistência temporal financeira

O review identificou que locks não impedem regressão do relógio. A seleção agora
exige `as_of >= max(debt.updated_at, snapshot.occurred_at)` após validar o instante
UTC e antes de consultar políticas ou retornar inelegibilidade. Caso contrário,
lança FinancialStateUnavailableError com mensagem estática. Não recupera saldo
antigo, não corrige timestamps e não devolve candidatos parciais. Igualdade é válida.

Fixtures financeiras foram alinhadas ao relógio fixo; atualizações de saldo usam
um instante fixo anterior à avaliação. A implementação financeira de produção
permanece inalterada. Foram adicionados 20 casos: ambos os timestamps em -1/0/+1
microssegundo diante de FOUND, ausência e inelegibilidade; e uma atualização V2
coerente avaliada antes/exatamente no instante financeiro. As rejeições verificam
uma única captura de relógio e nenhuma consulta de políticas.

Validação local após o P2: 88 integrações direcionadas aprovadas em 24,12 s,
incluindo os 15 testes de concorrência; 1.155 unitários aprovados em 4,47 s;
Ruff, formatação (483 arquivos) e Mypy (335 arquivos) aprovados. O conjunto final
tem 2.606 testes: 1.155 unitários e 1.451 integrações; 152 casos acima do NEG-30.
Os comandos completos locais acima são o baseline anterior ao P2; não são
apresentados como uma nova execução integral após a correção. A nova execução
integral com cobertura ocorre no Backend Validation do CI. O resultado final e
o link da execução correspondente ficam registrados na descrição e nos checks
do [PR #22](https://github.com/Lisbooa16/negocia-ai/pull/22), sem merge automático.

## Limitações e sequência

O protocolo serializa operações do mesmo tenant e pode gerar contenção. SQL
privilegiado fora do protocolo não recebe garantia de consistência concorrente.
O resultado pode ficar obsoleto após a transação; não constitui autorização para
ofertar. NEG-32 deverá compor seleção, resolução e auditoria na mesma fronteira;
NEG-39 tratará elegibilidade definitiva. Não foram criados endpoints, cache,
ofertas, cálculos financeiros ou política vencedora. Nenhum merge do NEG-31.

Contratos, SQL e exemplos reproduzíveis:
[ADR-020](adr/ADR-020-policy-candidate-selection.md).
