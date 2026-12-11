# NEG-29 — Configurar descontos mínimos e máximos

Branch: `feat/NEG-29`. Baseline: `43bbceb8b9bbf1329a6e3bcd2f7a84a7d4549ba2`.

## Implementação

- Novo `src/modules/policy/domain/discount_limits.py`: DiscountLimits,
  DiscountDecision, DiscountRejectionReason e validação percentual compartilhada.
- `policy_terms.py`: delega os limites ao Value Object e expõe propriedade tipada,
  preservando campos, construção, asdict e persistência.
- `tests/unit/policy/test_discount_limits.py`: 109 casos adicionais, incluindo
  configuração, fronteiras, tipos, finitude, escala estrita, decisões contraditórias,
  contexto decimal alterado, imutabilidade e snapshots históricos.
- ADR-018 documenta decisões, contratos, exemplos executáveis e integrações futuras.

Os percentuais são unidades de porcentagem, com limites inclusivos. Solicitar
35% em 5/10/50 resulta em sucesso com `Decimal("35.00")`; 60% resulta em
`ABOVE_MAXIMUM`, sem percentual aprovado; 100% resulta em `INVALID_PERCENTAGE`.
O inicial vem de `version.terms.discount_limits.initial_pct`, sem fallback.

## Validação

Resultados locais:

| Verificação | Resultado |
| --- | --- |
| `uv sync --locked` | aprovado |
| `manage.py check` | sem problemas |
| `makemigrations --check --dry-run` | nenhuma alteração |
| `spectacular --validate --fail-on-warn` | aprovado |
| `pytest tests/unit` | 988 aprovados (109 novos) |
| `pytest tests/integration` | 1.363 aprovados em 717,22 s; um aviso de teardown |
| `pytest --cov=src --cov-branch --cov-report=term-missing` | 2.351 aprovados em 972,17 s; cobertura global 96%; sem avisos |
| `ruff check .` / `ruff format --check .` | aprovados |
| `mypy src` | 326 arquivos sem erros |
| `pre-commit run --all-files` | aprovado |
| Exemplo executável do ADR-018 | aprovado |

Integração usa PostgreSQL 17.12 e Redis 7.4.12 reais em containers dedicados,
com bancos separados e bancos Redis 15/14 para as duas execuções independentes.
Smoke Docker local: build, três serviços saudáveis, migrations duas vezes,
inicialização de chave duas vezes, readiness HTTP 200, UID 10001 e conexão
PostgreSQL/Redis aprovados. A revisão automática bloqueou o comando de simulação
de indisponibilidade com motivo genérico `blocked by policy`; essa parte do
smoke não foi executada localmente.

Aviso da integração: a tentativa de remover o banco de teste ao encerrar atingiu
`statement timeout` (OperationalError). Nenhum teste falhou; os bancos usados
são descartáveis e dedicados a esta validação.

A execução completa posterior concluiu também o teardown sem avisos.
`discount_limits.py` e `policy_terms.py` atingiram 100% de cobertura,
incluindo os branches, na execução completa.
Os containers temporários de testes e smoke foram removidos ao final.

## Limitações e próximos consumidores

Nenhum cálculo monetário, oferta, contraproposta, seleção ou autorização foi
implementado. `accepted` não é autorização de negociação. Pricing Engine deverá
verificar valor positivo após arredondamento. NEG-30 permanece separado.
Sem novos models, migrations, endpoints, eventos ou dependências.
Os três jobs do CI foram preservados. CI remoto não foi executado nesta entrega
local; sua aprovação permanece pendente. Nenhum merge foi realizado.
