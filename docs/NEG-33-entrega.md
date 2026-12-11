# NEG-33 — Money Value Object

Baseline develop: 7b4cd399fc5ed891f4005ccc9b413163a4979cab, sem commits posteriores.
Implementados Money estrito, factory explícita, conversão exata de centavos e
isolamento completo do contexto de exact_amount. Ver ADR-022.
Testes cobrem tipos, escala, limites, rounding, imutabilidade e contextos adversos.
Sem migrations, endpoints, persistência ou alteração de contratos debts/policy.

Validação real: uv sync --locked aprovado; baseline unitário 1193; após mudança
1218 testes aprovados em 7,59 s; Ruff check/format, Mypy (342 arquivos) e
git diff --check aprovados. Regressões debts/policy incluídas na suíte unitária.

Revisão P2: factory valida moeda antes da quantização. Regressões adicionais
para máximo, zero negativo e tipos inválidos. Cobertura final do Money: 100%.
