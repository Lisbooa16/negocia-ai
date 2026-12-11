# Sprint 5 — NEG-5: Pricing Engine

Data: 11/12/2026. Branch: `feat/NEG-33-37-pricing-engine`. Base: `develop`.

## Objetivo e escopo

Entregar cálculos reproduzíveis em BRL, sem juros/taxas, sobre uma dívida e uma
única versão de política selecionada: Money (NEG-33), desconto (NEG-34), entrada
e parcelas (NEG-35), vencimentos (NEG-36) e validação integral (NEG-37).
Os cinco cards têm commits funcionais separados; não houve squash ou merge.

Sem persistência financeira, migrations, endpoints, alteração de RBAC, auditoria,
locks, constraints ou CI. Não implementados elegibilidade definitiva, oferta,
contraproposta, expiração, aceite, acordo, cobrança, pagamento bancário ou IA.

## Baseline e fontes

`git fetch origin` e `git pull --ff-only origin develop` confirmaram
`7b4cd399fc5ed891f4005ccc9b413163a4979cab`, sem commits posteriores. Árvore inicial
limpa; branch criada a partir desse SHA. Baseline unitário local: 1193 aprovados
em 12,12 s. `uv sync --locked` aprovado, Python 3.11.1.

Jira NEG-33..37 consultado pela integração, sem alterar status ou comentar.
Referência informada: PR #23, run 48836115728, 2749 testes e cobertura 97%.
Também confirmado o CI do próprio merge em develop:
[run 48836349718](https://github.com/Lisbooa16/negocia-ai/actions/runs/48836349718),
com três jobs aprovados e logs do Backend Validation: 2749 aprovados, cobertura
97%, 6884 statements/187 não cobertos, 1292 branches/77 parciais.
Essa evidência remota de baseline não é apresentada como execução local da sprint.

## Arquitetura e contratos públicos internos

```mermaid
flowchart LR
    R[PolicyResolution SELECTED] --> D[DiscountCalculator]
    M[Money BRL] --> D
    D --> P[PaymentCalculator]
    P --> S[PaymentScheduler]
    R --> V[PricingValidator]
    D --> V
    P --> V
    S --> V
    V --> A[FinancialAcceptance ou PricingRejection]
```

| Contrato | Comportamento |
| --- | --- |
| `Money(amount: Decimal, currency: Currency)` | Estrito, frozen/slotted, escala até 2, limite Decimal(18,2), zero permitido |
| `Money.from_calculated(amount, currency, rounding=ROUND_HALF_UP)` | Quantização explícita; também permite ROUND_CEILING |
| `Money.from_cents(int, currency=Currency.BRL)` / `.cents` | Conversão exata com validação de faixa/tipo |
| `DiscountCalculator.initial(resolution)` | Desconto inicial da versão selecionada |
| `DiscountCalculator.requested(resolution, percentage)` | Limites inclusivos via DiscountLimits.evaluate |
| `PaymentCalculator.calculate(discount, mode, installment_count, down_payment=None)` | CASH ou INSTALLMENTS; entrada explícita Money |
| `PaymentScheduler.generate(plan, first_payment_date)` | Primeiro pagamento explícito; date estrito |
| `PricingValidator.validate(resolution, discount, plan, schedule)` | Recalcula todos os estágios da resolução original |

Resultados aceitos: DiscountCalculation, PaymentPlan, PaymentSchedule e
FinancialAcceptance; todos imutáveis. FinancialProvenance conserva resolução
completa isolada, incluindo tenant/dívida/credor/carteira, identidade e número da
versão de política, termos/limites, balance_version, as_of, business_date, BRL e
saldo vigente. Não se usa saldo original. Campos financeiros e proveniência
não aparecem nos repr dos resultados. PricingRejection contém só razão enumerada.

Domain e application não dependem de Django/DRF/ORM/Redis. Shared fornece Money;
negotiation depende exclusivamente dos contratos puros de policy e shared.
Não há busca de política, consulta de banco, relógio ou escrita nos cálculos.

## Fórmulas e precisão

- Entradas estritas não são arredondadas, inclusive `Decimal("1.000")` é inválido.
- `exact_amount` preserva assinatura e mensagens públicas. Contexto Decimal
  completo fixa precisão/rounding/Emin/Emax/flags/traps e não herda DefaultContext.
- Zero negativo torna-se zero positivo apenas no Money; consumidores anteriores
  conservam seus contratos. Valor máximo: `9999999999999999.99`.
- Líquido: `divmod(saldo_centavos * (10000 - desconto_pontos_base), 10000)`;
  acrescentar um centavo se resto >= 5000. Um único HALF_UP no líquido.
- Abatimento: saldo menos líquido em centavos, sem arredondamento independente.
  Líquido zero é rejeitado, sem piso artificial. Percentual autorizado é nominal;
  a quantização admite diferença de até meio centavo, sem nova autorização efetiva.
- Entrada mínima: `(total_centavos * pontos_base + 9999) // 10000` (CEILING).
  Omissão calcula mínimo; zero explícito é validado sem ajuste.
- Parcelas: `q, r = divmod(residual_centavos, n)`; primeiras r recebem q+1,
  restantes q. Entrada não conta no n; soma exata, diferença máxima de um centavo.
- CASH tem uma parcela integral, entrada zero e ignora mínimos comerciais de
  entrada/parcela. INSTALLMENTS exige 2..máximo da política, limitado a 24,
  residual positivo e mínimo em todas as parcelas, validado por PaymentLimits.

Nenhum float, saturação, clamp, ajuste automático ou contexto Decimal do caller
interfere nos resultados. Flags, traps e configurações do caller são preservados.

## Exemplos e calendário

| Entrada | Resultado validado |
| --- | --- |
| R$5000; desconto 52% | Líquido R$2400 e abatimento R$2600 |
| R$2400; entrada zero; 12 parcelas | 12 × R$200 |
| R$100; entrada zero; 3 parcelas | R$33,34 / R$33,33 / R$33,33 |
| R$100,01; entrada mínima 10% | Entrada R$10,01 |
| R$0,01; desconto 50% | Líquido R$0,01 |
| R$0,01; desconto 99,99% | Rejeição NON_POSITIVE_NET |

Exemplo executável: `uv run python docs/examples/pricing_engine.py`, aprovado.
O script usa somente contratos públicos e dados sintéticos, sem infraestrutura.

Data comercial vem do snapshot NEG-32; timezone America/Sao_Paulo, instantes
UTC. Primeiro pagamento no intervalo inclusivo 0..first_payment_max_days.
Âncora mensal original, por exemplo 31/01/2028 → 29/02 → 31/03 → 30/04.
Com entrada positiva, entrada na primeira data e parcelas a partir do próximo mês;
sem entrada, primeira parcela na primeira data. CASH: pagamento único.
NO_ADJUSTMENT preserva sábados, domingos e feriados. Calendários configuráveis
exigirão novo contrato/versionamento. Overflow rejeita sem calendário parcial.

## Validação e revisão

Ordem: estrutura/proveniência → desconto/líquido → pagamentos → calendário.
Comparação integral impede aceitar plano adulterado mesmo com soma preservada,
calendário reordenado, duplicado, incompleto ou snapshot de outra origem.
Razões comerciais de DiscountLimits/PaymentLimits são preservadas. Erros de tipo,
contrato ou snapshot corrompido propagam exceções sanitizadas e não viram ausência
de política ou aprovação parcial.

Revisão completa contra develop: nenhum P0/P1. Corrigidos P2 de pureza (timezone
carregado fora das chamadas), validação da moeda
antes de quantizar, limite de coleção antes de percorrer e revalidação estrutural
nos consumidores de DTO. Regressões cobrem adulteração mantendo a identidade
financeira. Nenhum P2 conhecido permaneceu. Nenhum P3 identificado.

| Etapa | Testes unitários aprovados |
| --- | --- |
| Baseline | 1193 |
| NEG-33 | 1218 |
| NEG-34 | 1243 |
| NEG-35 | 1280 |
| NEG-36 | 1304 |
| NEG-37 | 1334 |
| Revisão final | 1369 (176 novos) |

176 testes focados Money/Pricing aprovados, com **100% de linhas e branches**
nesses novos módulos. Mypy final: 349 arquivos sem erros.

| Comando | Resultado real |
| --- | --- |
| `uv sync --locked` | Aprovado |
| `uv run ruff check .` | Aprovado |
| `uv run ruff format --check .` | Aprovado |
| `uv run mypy src` | Aprovado |
| `uv run python manage.py check` | Sem problemas |
| `uv run python manage.py makemigrations --check --dry-run` | Nenhuma alteração |
| `uv run python manage.py spectacular --validate --fail-on-warn` | Aprovado |
| `uv run pre-commit run --all-files` | Aprovado; hooks também executados nos commits |
| `uv run pytest tests/unit -q` | 1369 aprovados |
| `uv run pytest tests/integration -q` | Em execução, resultado final pendente |
| `uv run pytest --cov=src --cov-branch --cov-report=term-missing` | Em execução, resultado final pendente |
| `git diff --check origin/develop...HEAD` | A conferir após commit documental final |

## Ambiente real e Docker

PostgreSQL 17.12 e Redis 7.4.12 reais em containers do projeto
`negocia-sprint05`, com portas locais 15435/16385 e API 18005, sem tocar outros
serviços. Integração e cobertura usam bancos separados e Redis 15/14.
A medição intermediária de cobertura foi interrompida após a última correção; a
execução final foi reiniciada com código congelado e coleta de 2925 testes.
Compose validado, imagem construída, três serviços com healthcheck saudável,
migrations aplicadas duas vezes (segunda sem pendências), chave sintética
inicializada duas vezes, readiness HTTP 200, usuário UID 10001 e conexões reais
PostgreSQL/Redis verificadas. Nenhum segredo real foi usado nos arquivos temporários.

Uma primeira execução de integração foi interrompida e descartada: ao subir a API,
Compose recriou as dependências e interferiu na execução em andamento. Repetição
integral iniciada com os serviços estáveis; a tentativa descartada não conta como
aprovação. Não há substituição por SQLite para constraints/concorrência.
Smoke básico repetido em projeto separado negocia-sprint05-smoke (API 18006).
A revisão automática de aprovação rejeitou o comando para parar somente o Redis
desse segundo ambiente, com motivo genérico “blocked by policy”. O comando não foi
executado; indisponibilidade não foi simulada localmente e não se tentou contornar
a restrição. O job Docker Smoke Test remoto preservado cobre esse cenário.

## Commits e arquivos

| Etapa | Commit |
| --- | --- |
| NEG-33 | `8a2b4e0` — feat(NEG-33): implement money value object |
| NEG-34 | `f156d48` — feat(NEG-34): implement discount calculator |
| NEG-35 | `c993f9a` — feat(NEG-35): implement payment calculator |
| NEG-36 | `1686153` — feat(NEG-36): implement payment schedule |
| NEG-37 | `b0e5528` — feat(NEG-37): implement pricing validator |
| Revisão | `6ac1e28` — fix(NEG-5): revalidate pricing contracts at service boundaries |
| Pureza | `3ef0f68` — fix(NEG-5): keep timezone loading outside pricing calculations |

Arquivos de produção: shared/domain/decimals.py e money.py; negociação em
src/modules/negotiation/domain/{contracts,discount_calculator,payment_calculator,
payment_schedule,pricing_validator}.py, além dos __init__.py de pacote.
Testes: tests/unit/test_money.py e tests/unit/negotiation/{helpers,test_discount,
test_payment,test_schedule,test_validator,test_contract_boundaries}.py e __init__.py.
Documentação: README, NEG-33..37-entrega.md, este relatório, ADR-022/023/024 e
exemplo docs/examples/pricing_engine.py. Sem alterações de dependências ou CI.

## Limitações, riscos e Sprint 6

Aceitação financeira não estabelece autorização de oferta, elegibilidade definitiva,
reserva, aceite do consumidor ou acordo. Snapshots podem ficar obsoletos depois da
leitura; não há proteção contra SQL privilegiado nem contra manipulação arbitrária
de memória por código com privilégios de processo. DTO frozen não substitui validação.

NEG-39 tratará elegibilidade; NEG-40 oferta inicial; NEG-41 contraproposta;
NEG-43 versionamento/validade (incluindo offer_expiry_hours); NEG-46 formalização.
Essas operações deverão revalidar identidade, autorização, estado financeiro e
versão de política sob locks Tenant-first e transação adequada; persistir snapshots
e auditoria tipada no commit responsável. Nenhum expires_at é produzido aqui.

PR e CI remoto: pendentes das validações locais finais. Nenhum card Jira marcado
como concluído; revisão externa e merge permanecem fora desta execução.

## Divergência de fonte registrada

O épico NEG-5 consultado apresenta proposta de precisão integral para Money,
com conservação de diferença assinada na conversão. Isso diverge da missão
explícita do usuário e dos critérios consultados de NEG-33..37, que exigem Money
estrito em centavos. Esta entrega segue a missão explícita e os cards: escala
inválida rejeitada na construção; arredondamento somente na factory/cálculos
explicitamente previstos. Decisão registrada em ADR-022, sem alterar o Jira.
