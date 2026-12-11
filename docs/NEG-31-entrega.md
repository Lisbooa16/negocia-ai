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
| Testes | unitários em `test_candidates.py`; integrações em `candidate_helpers.py`, `test_candidates.py`, `test_candidate_concurrency.py`, `test_candidate_integrity.py` |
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
Resultados medidos serão registrados ao concluir a execução.

Quinze testes de concorrência já aprovados em PostgreSQL real usam conexões
independentes, Events e evidência de espera em pg_stat_activity. Cobrem ambas as
ordens de commit contra atualização financeira, publicação, desabilitação,
inativação de credor/carteira, suspensão de tenant e revogação de Membership;
um teste confirma independência entre tenants.

## Validações locais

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
| `uv run pytest tests/integration` | execução em andamento |
| `uv run pytest --cov=src --cov-branch --cov-report=term-missing` | execução em andamento |
| `uv run ruff check .` | aprovado |
| `uv run ruff format --check .` | 481 arquivos formatados |
| `uv run mypy src` | 335 arquivos sem erros |
| `uv run pre-commit run --all-files` | pendente de execução final |

Smoke: build e healthchecks aprovados; migrations executadas duas vezes;
inicialização da chave executada duas vezes; readiness 200; processo UID 10001.
A revisão automática bloqueou o comando de interrupção temporária dos serviços
para verificar outages; essa etapa não foi executada. Os três jobs existentes de
CI permanecem preservados. O resultado do CI do NEG-31 ainda não foi confirmado.

## Limitações e sequência

O protocolo serializa operações do mesmo tenant e pode gerar contenção. SQL
privilegiado fora do protocolo não recebe garantia de consistência concorrente.
O resultado pode ficar obsoleto após a transação; não constitui autorização para
ofertar. NEG-32 deverá compor seleção, resolução e auditoria na mesma fronteira;
NEG-39 tratará elegibilidade definitiva. Não foram criados endpoints, cache,
ofertas, cálculos financeiros ou política vencedora. Nenhum merge do NEG-31.

Contratos, SQL e exemplos reproduzíveis:
[ADR-020](adr/ADR-020-policy-candidate-selection.md).
