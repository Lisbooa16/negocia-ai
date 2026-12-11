# Sprint 5 — NEG-5: Pricing Engine

Data: 11/12/2026. Branch: feat/NEG-33-37-pricing-engine.
PR único: https://github.com/Lisbooa16/negocia-ai/pull/24, base develop.
Sem merge e sem alteração de status no Jira.

## Objetivo e escopo

NEG-33 Money, NEG-34 desconto, NEG-35 entrada/parcelamento, NEG-36 calendário,
NEG-37 validação integral: cinco cards, 21 SP. Domínio puro em shared/negotiation,
sem juros/taxas, uma dívida e uma única versão de política por cálculo.
Sem endpoints, migrations, persistência, alterações de permissões/autenticação,
isolamento, locks, constraints, auditoria ou CI. Não há IA, oferta ou acordo.

## Baseline, histórico e re-review

Base develop confirmada por fetch/pull --ff-only:
7b4cd399fc5ed891f4005ccc9b413163a4979cab, sem commits posteriores no início.
Árvore inicial limpa. Baseline unitário local: 1193 aprovados. Baseline remoto:
2749 testes e 97% de cobertura; três jobs aprovados no
[run do merge 48836349718](https://github.com/Lisbooa16/negocia-ai/actions/runs/48836349718).
Referência fornecida: PR #23 e run 48836115728. Fontes Jira consultadas sem escrita.

A instrução mais recente do usuário e as revisões do PR #24 determinaram precisão
integral durante cálculos e conversão apenas na fronteira contratual. Foram lidas
as reviews [6303875766](https://github.com/Lisbooa16/negocia-ai/pull/24#pullrequestreview-6303875766)
e [6305051425](https://github.com/Lisbooa16/negocia-ai/pull/24#pullrequestreview-6305051425),
além do acompanhamento do commit documental 83a41e3. Os sete commits anteriores
e esse commit documental foram preservados, sem squash, rebase ou force push.
A convenção inicial de centavos foi substituída por esta decisão vigente.
CI verde da convenção anterior não valida os critérios corrigidos.

## Arquitetura e integração

```mermaid
flowchart LR
    R[PolicyResolution SELECTED] --> D[DiscountCalculator: exato]
    M[Money: Decimal integral] --> D
    D --> P[PaymentCalculator: conversão contratual]
    P --> S[PaymentScheduler: valores pagáveis]
    R --> V[PricingValidator]
    D --> V
    P --> V
    S --> V
    V --> A[FinancialAcceptance ou PricingRejection]
```

Shared fornece Money, MonetaryConversion e operações exatas por coeficientes
inteiros/expoentes. Negotiation usa somente os contratos puros de shared/policy.
Sem Django, DRF, ORM, Redis, I/O ou relógio nas chamadas de cálculo.
Timezone comercial fixa carregada na inicialização; business_date vem do snapshot.

## Contratos públicos internos

| Contrato | Responsabilidade |
| --- | --- |
| Money(Decimal, Currency.BRL) | Preserva valor/escala integral; finito, não negativo, até MAX_AMOUNT |
| Money.cents / from_cents(int) | Conversão exata; fração de centavo é rejeitada, sem arredondar |
| Money.to_payable(rounding=ROUND_HALF_UP) | MonetaryConversion com exact, payable, adjustment assinado e rounding |
| DiscountCalculator.initial / requested | Líquido e abatimento EXATOS, usando DiscountLimits |
| PaymentCalculator.calculate | Fronteira HALF_UP, mínimo exato/CEILING e distribuição em centavos |
| PaymentScheduler.generate | Calendário mensal dos valores já pagáveis, sem conversão |
| PricingValidator.validate | Recompõe todos os estágios a partir da resolução original |

Money e todos os resultados são frozen/slotted; valores/percentuais/proveniência
não aparecem nos repr ou erros. exact_amount mantém assinatura, validações e erros
anteriores; campos Decimal de saldo, PolicyTerms e PaymentTerms permanecem estritos
em centavos. from_calculated foi substituída por to_payable para conservar a origem.

DiscountCalculation conserva base, discount e net exatos e percentual nominal.
FinancialProvenance contém resolução isolada completa: tenant/debt/creditor/portfolio,
policy/version/numero da versão, termos, balance_version, as_of, business_date,
BRL e saldo vigente. O valor original da dívida não participa do cálculo.

PaymentPlan preserva desconto e proveniência, conversion (exato/pagável/ajuste),
payable_discount, minimum_down_payment (conversão exata/pagável/ajuste), modalidade,
entrada e parcelas. Propriedades: exact_total, total, conversion_adjustment,
minimum_down_payment_exact e minimum_down_payment_payable.
Rejeições transportam somente motivo controlado, sem condições parcialmente aceitas.
Erros de contrato/snapshot não são mascarados como rejeição comercial.

## Fórmulas e arredondamento

1. Líquido exato = saldo × (10000 - desconto_pontos_base) × 10^-4.
2. Abatimento exato = saldo - líquido exato. Nenhuma quantização no NEG-34.
3. Total pagável = HALF_UP(líquido exato, centavos), exclusivamente no NEG-35.
4. Ajuste assinado = total pagável - líquido exato; não é Money negativo.
5. Abatimento pagável = saldo - total pagável.
6. Entrada mínima exata = total PAGÁVEL × percentual em pontos-base × 10^-4.
7. Entrada mínima pagável = CEILING(mínimo exato, centavos).
8. q,r = divmod(residual_centavos,n); primeiras r parcelas recebem q+1, demais q.

Duas identidades: saldo = abatimento exato + líquido exato;
saldo = abatimento pagável + total pagável. Ajuste conserva toda diferença.
Nenhum float, clamp, saturação, juros, taxa, piso artificial ou ajuste automático.
O percentual nominal é autorizado antes da conversão; o ajuste não redefine
a autorização pelo percentual monetário efetivo.
Resultado não depende de precisão/rounding/traps/flags/Emin/Emax do caller ou de
DefaultContext. Aritmética exata usa inteiros; quantização usa contexto completo isolado.

CASH tem uma parcela integral e entrada zero, ignorando mínimos comerciais.
INSTALLMENTS tem 2..máximo da política, até 24; entrada não conta como parcela.
Residual e parcelas são positivos e cada parcela respeita o mínimo da política.
Entrada explícita deve ser exatamente representável em centavos; não é arredondada.
Total pagável zero é rejeitado no NEG-35, mesmo com líquido exato positivo.

## Exemplos verificados

| Entrada | Exato / pagável / ajuste |
| --- | --- |
| Saldo 0.01; desconto 50% | Líquido 0.005; pagável 0.01; ajuste +0.005 |
| Saldo 0.01; desconto 99.99% | Líquido 0.000001 aceito; pagável zero rejeitado no NEG-35 |
| Saldo 14.60; desconto 91.37% | 1.25998 → 1.26; ajuste +0.00002 |
| Saldo 14.60; desconto 91.41% | 1.25414 → 1.25; ajuste -0.00414 |
| Total pagável 100.01; mínimo 10% | Mínimo exato 10.001; pagável 10.01 |
| Saldo 5000; desconto 52%; entrada zero | Líquido/pagável 2400; 12 × 200 |
| Total 100; entrada zero; 3 parcelas | 33.34 / 33.33 / 33.33 |

Exemplos executáveis: README e `uv run python docs/examples/pricing_engine.py`.
Dados sintéticos, sem autorização ou atualidade estabelecida por construção manual.

## Calendário e validador

date estrito, sem datetime; primeiro pagamento explícito, com prazo inclusivo
0..first_payment_max_days avaliado por PaymentLimits. Âncora original mensal:
31/01/2028 → 29/02 → 31/03 → 30/04. Entrada positiva na primeira data e parcelas
a partir do mês seguinte; sem entrada, primeira parcela na primeira data.
CASH tem um item. NO_ADJUSTMENT: fins de semana e feriados preservados.
Overflow rejeita sem calendário parcial. Calendário útil exigirá contrato futuro.
Implementação de datas do NEG-36 preservada, sem novo arredondamento.

Precedência do validador: estrutura/proveniência → desconto exato → pagamentos e
conversões → calendário. Recalcula pelos serviços, sem duplicar fórmulas.
Compara representações exatas/pagáveis, ajustes, mínimos, centavos, ordem, tipos,
índices e datas. Detecta adulterações de 0.000001 mesmo com soma preservada,
além de alterações do ajuste assinado, mínimo e abatimento pagável.

## Correções P1

| Apontamento | Correção e evidência |
| --- | --- |
| Money rejeitava precisão adicional | Preserva escala e separa cents exato de MonetaryConversion; testes 1.25998/1.000/0.000001 |
| Desconto arredondava prematuramente | Produto exato por coeficientes; testes 0.005 e 0.000001 aceitos |
| Plano não preservava conversão/mínimo | Conversões completas, abatimento pagável e mínimos exato/CEILING; adulterações rejeitadas |

Os três P1 foram implementados e cobertos por testes. Revisão externa permanece
pendente; nenhuma thread foi marcada como resolvida automaticamente.
Revisão interna não identificou P0 ou P1/P2 remanescente no código corrigido.

## Validações da correção

Unitários: 1419 aprovados (1193 baseline + 226 novos, 50 acima da versão anterior).
Foco Money/arithmetic/negotiation: 226 aprovados, 100% de linhas e branches.
Mypy: 350 arquivos sem erros. Ruff check/format aprovados. Nenhuma configuração
de cobertura, segurança, CI ou teste legado foi enfraquecida.

| Comando | Resultado da versão corrigida |
| --- | --- |
| uv sync --locked | Aprovado |
| uv run ruff check . / ruff format --check . | Aprovados |
| uv run mypy src | Aprovado, 350 arquivos |
| manage.py check | Aprovado |
| makemigrations --check --dry-run | Nenhuma alteração |
| spectacular --validate --fail-on-warn | Aprovado |
| pre-commit run --all-files | Aprovado |
| pytest tests/unit -q | 1419 aprovados |
| pytest tests/integration -q | 1556 aprovados, 1 aviso de teardown, 610,38 s |
| pytest --cov=src --cov-branch --cov-report=term-missing | 2975 aprovados, sem avisos, 911,16 s; cobertura 97% |
| git diff --check | Aprovado no diff local; repetir após commit final |

Resultados históricos ANTERIORES à correção: Linux 2925 aprovados, cobertura 97%
em 947,66 s; integração Linux 1556 aprovados em 595,88 s. Ambas tiveram aviso no
teardown do banco (statement timeout), sem falha de teste. Windows: integração
1555 aprovados/1 falha e suíte completa 2924 aprovados/1 falha no teste legado
identity/test_rate_limiter.py::test_limit_remains_enforced_in_last_fraction_of_second
(janela Redis de 400 ms). Não contabilizados como aprovação. Regressão do mesmo
arquivo repetida por IPv4 explícito: 7 aprovados em 8,41 s, sem alterar o teste.
Os resultados históricos não substituem a validação do código corrigido.

## Docker, limitações e segurança

PostgreSQL 17.12 e Redis 7.4.12 reais. Projetos isolados negocia-sprint05 e
negocia-sprint05-smoke, API 18005/18006 e portas de teste 15435/16385.
Compose validado, imagem construída, serviços saudáveis, migrations aplicadas
duas vezes, chave sintética inicializada duas vezes, UID 10001, readiness 200 e
conexões PostgreSQL/Redis verificadas. Sem interrupção de serviços alheios.

A revisão automática de aprovação rejeitou o comando para parar o Redis do
segundo projeto isolado, motivo “blocked by policy”. Smoke local de indisponibilidade
não foi executado; restrição não foi contornada. O job Docker Smoke Test existente
no CI cobre indisponibilidade; seu resultado no SHA final deve ser observado.

Uma tentativa inicial de integração foi descartada após Compose recriar dependências.
Medições intermediárias interrompidas não contam como aprovação. Os testes finais
usam snapshot Git imutável, bancos e bancos Redis dedicados. Não há SQLite como
substituto de constraints/concorrência PostgreSQL. Temporários contêm só dados sintéticos.

## Commits e arquivos

| Etapa | Commit preservado |
| --- | --- |
| NEG-33 | 8a2b4e0 |
| NEG-34 | f156d48 |
| NEG-35 | c993f9a |
| NEG-36 | 1686153 |
| NEG-37 | b0e5528 |
| Fronteiras | 6ac1e28 |
| Timezone | 3ef0f68 |
| Documentação anterior | 83a41e3 (nome original preservado) |

Correção P1: 6658d223f3fc735d4eabdb5dff5c5853eb245fb9,
fix(NEG-33-37): preserve exact amounts through payment boundary.
Documentação final em commit adicional, sem reescrever os anteriores.
Arquivos afetados: shared/domain/{money,exact_arithmetic}.py;
negotiation/domain/{contracts,discount_calculator,payment_calculator,pricing_validator}.py;
testes Money e negotiation, incluindo test_exact_precision.py; README, ADR-022,
ADR-024 e relatórios NEG-33..37/SPRINT-05. Scheduler preservado; nenhuma migration,
interface externa, permissão ou dependência de projeto adicionada.

## Preparação para Sprint 6 e riscos

Aceitação financeira não é autorização de oferta, reserva, aceite ou acordo.
Snapshots podem ficar obsoletos; frozen não impede código privilegiado de modificar
memória. Consumidores devem usar a validação e refazer o estado na transação final.
NEG-39 tratará elegibilidade, NEG-40 oferta inicial, NEG-41 contraproposta,
NEG-43 versões/validade e NEG-46 formalização. Revalidar identidade, autorização,
saldo e política sob locks Tenant-first; persistir snapshots e auditoria tipada no
commit responsável. Não gerar expires_at aqui nem confundir prazo de oferta com
prazo do primeiro pagamento. PR permanece aberto para revisão externa, sem merge.

## Fechamento da validação local da correção

Snapshot Git imutável: 6658d223f3fc735d4eabdb5dff5c5853eb245fb9, arquivado sem
.env/.git/.venv e extraído nos runners Linux dedicados negocia-pr24-full e
negocia-pr24-integration. Python 3.11.1, Django 5.2.20, PostgreSQL 17.12 e Redis
7.4.12. Bancos PostgreSQL separados; bancos Redis 10/9. uv sync --locked aprovado.

2975 testes aprovados no total, sem avisos; 1556 na execução independente de
integração, com um aviso de statement timeout no teardown. Unitários: 1419.
Incremento: +226 desde NEG-32 e +50 nesta correção sobre os 2925 anteriores.
Cobertura global 97%: 7364 statements/187 ausentes; 1516 branches/77 parciais.
Foco Money/exact_arithmetic/negotiation: 226 testes, 100% de linhas/branches.
Mypy: 350 arquivos; Ruff, formato, pre-commit, Django check, schema e ausência de
novas migrations aprovados. Exemplos de README e pricing_engine.py executados.

Diff da sprint contra develop: 30 arquivos. O calendário de domínio não foi
alterado pela correção P1. Nenhum P0/P1/P2 conhecido permanece no código.
Os resultados e o link da execução remota do SHA final serão registrados na
descrição e nos checks do PR #24; revisão externa permanece pendente.

Smoke final repetido no projeto negocia-pr24-smoke, API local 18007, com imagem
reconstruída do código corrigido: Compose válido, três healthchecks saudáveis,
migrations duas vezes (segunda sem pendência), chave sintética inicializada duas
vezes, UID 10001 e readiness HTTP 200. O teste local de parada de dependências
continua não executado após a rejeição automática já registrada. Os projetos
isolados permanecem disponíveis; não se usou método alternativo para contornar
uma parada rejeitada pela política automática.
