# NEG-6 — Negotiation Engine

## Diagnóstico e plano incremental

Base limpa em `develop`, fetch confirmado em 11/12/2026:
`efdb237887fe60b2c3fb471eae39aa244b9d2917`. PR #24 integrado; NEG-33..37
em Feito no Jira. NEG-6 e NEG-38..44 lidos integralmente, incluindo DoD.
Branch `feature/NEG-6-negotiation-engine`. Nenhum merge automático.

Baseline medido: uv sync --locked aprovado; 1419 unitários aprovados em 11,66 s;
Ruff lint/format aprovados (524 arquivos); Mypy 350 arquivos sem erros.
Suíte completa PostgreSQL 17 / Redis 7.4 iniciada em banco dedicado; resultado
ainda pendente. Uma segunda execução usa worktree imutável no SHA base em Linux.
Resultados históricos não são apresentados como novas medições.

Ordem: NEG-38 sessão/eventos/idempotência → NEG-39 elegibilidade/gate de acordos
→ NEG-40 revisões/opções → NEG-41 busca por orçamento → NEG-42 matriz
→ NEG-43 validade/refresh → NEG-44 histórico. Validar e commitar cada incremento.

## Segurança e limites

NEG-25 mantém acesso público desabilitado. Gate de acordos deverá permanecer
fechado até NEG-46. Sem aceite, acordo, pagamento, frontend, IA ou canais externos.
NEG-45/46 repetirão revalidações na própria transação; NEG-47, NEG-54/55 e
NEG-58/59/60 ficam como integrações futuras. Nenhuma declaração de conformidade LGPD.

Status do épico: implementação em andamento; gates e aceite final pendentes.
