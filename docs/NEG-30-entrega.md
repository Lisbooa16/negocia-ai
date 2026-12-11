# NEG-30 — Configurar limites de parcelamento e entrada

Branch: `feat/NEG-30`. Baseline: `92a8435a4e3cbe848b81950ae13ea6a6699f5dc7`.

## Implementação

- Criados `src/modules/policy/domain/payment_limits.py`: PaymentLimits,
  PaymentDecision e PaymentRejectionReason; avaliação financeira e dois métodos
  independentes para prazos em dias corridos e duração em horas.
- Criado `src/modules/policy/domain/payment_terms.py`: PaymentTerms, PaymentMode,
  canonicalização estrutural e conversão exata para centavos.
- Modificado `policy_terms.py`: delega invariantes e expõe payment_limits sem
  adicionar campo persistido; preserva DiscountLimits, asdict e contratos HTTP.
- Criado `tests/unit/policy/test_payment_limits.py`: 103 casos adicionais.
- Criado ADR-019 e atualizado README com contratos e exemplo executável.

PaymentLimits recebe os cinco limites já existentes, é frozen/slotted e compara
por valor. PaymentTerms recebe modalidade explícita, total, entrada, tuple de
parcelas e Currency.BRL. Valores inválidos e estrutura inválida lançam
InvalidPolicyError. A avaliação recebe o objeto e retorna decisão sem input bruto.
accepted deve ser bool; sucesso não tem motivo, rejeição exige enum controlado.

CASH exige um pagamento integral e entrada separada zero, sem mínimos de entrada
ou parcela. INSTALLMENTS exige 2..max_installments parcelas, além da entrada,
residual positivo e cada parcela >= mínimo. Entrada zero é permitida quando o
percentual é zero. Parcelas desiguais e entrada mais 24 parcelas são permitidas.
Não há cálculo, ajuste, arredondamento ou inferência de modalidade.

Valores Decimal finitos e Decimal(18,2) são canonicalizados com exact_amount,
sem aceitar escala excessiva. A soma usa inteiros Python em centavos sem tolerância.
Entrada mínima compara `entrada_centavos * 10000` com
`total_centavos * percentual_basis_points`. A base é o valor negociado informado.
Precisão, traps e arredondamento globais não mudam o resultado nem são modificados.

A precedência é estrutura; modalidade/quantidade configurada; entrada residual;
percentual mínimo; cada parcela; soma. Razões controladas incluem
INVALID_PAYMENT_TERMS, INSTALLMENTS_NOT_ALLOWED, INSTALLMENT_LIMIT_EXCEEDED,
INVALID_DOWN_PAYMENT, DOWN_PAYMENT_BELOW_MINIMUM, INSTALLMENT_BELOW_MINIMUM e
TOTAL_MISMATCH. Modalidade, moeda e quantidade absoluta inválidas são erros
estruturais. Prazos retornam INVALID_FIRST_PAYMENT_DAYS,
FIRST_PAYMENT_DEADLINE_EXCEEDED, INVALID_OFFER_EXPIRY ou OFFER_EXPIRY_LIMIT_EXCEEDED.
Limites são inclusivos, dias começam em zero e horas em um. Sem relógio ou datas.

Exemplo executável e referência completa: [ADR-019](adr/ADR-019-payment-limits.md).
O exemplo foi executado com sucesso. Os testes cobrem tipos, limites, modalidades,
centavos, valores máximos, somas intermediárias acima do limite de campo, contexto
Decimal com precisão 1/traps, decisões contraditórias, imutabilidade e snapshots.
Uma execu??o isolada dos 103 novos casos atingiu 100% de cobertura nos dois
novos m?dulos, incluindo todas as ramifica??es.
Os testes existentes de API/adapters verificam compatibilidade na suíte de integração.

## Validações locais

Ambiente: Python 3.11.1; PostgreSQL 17.12 e Redis 7.4.12 reais em containers
exclusivos desta tarefa. Integração e cobertura usam bancos PostgreSQL separados e
Redis 15/14, sem compartilhar banco de testes com desenvolvimento.

| Comando | Resultado |
| --- | --- |
| `uv sync --locked` | aprovado |
| `uv run python manage.py check` | sem problemas |
| `uv run python manage.py makemigrations --check --dry-run` | nenhuma alteração |
| `uv run python manage.py spectacular --validate --fail-on-warn` | aprovado |
| `uv run pytest tests/unit` | 1.091 aprovados |
| `uv run pytest tests/integration` | em execução |
| `uv run pytest --cov=src --cov-branch --cov-report=term-missing` | em execução |
| `uv run ruff check .` | aprovado |
| `uv run ruff format --check .` | aprovado |
| `uv run mypy src` | 328 arquivos sem erros |
| `uv run pre-commit run --all-files` | aprovado; arquivos novos verificados também com --files |

## CI e limitações

O CI do merge NEG-29 foi consultado pelo conector GitHub: os três jobs
Fast quality checks, Backend Validation e Docker Smoke Test terminaram com sucesso
na [execução 48800328477](https://github.com/Lisbooa16/negocia-ai/actions/runs/48800328477).
O workflow foi preservado sem alterações. O CI do NEG-30 ainda não foi executado:
a implementação permanece local, sem push, PR ou merge. Sua aprovação remota é
pendência da Definition of Done, não um resultado local presumido.

Nenhuma dependência, model, tabela, migration, endpoint, permissão ou evento novo.
Nenhuma seleção, autorização ou oferta é implementada. Histórico pode reproduzir
validação, sem autorizar novas ofertas. NEG-31/32 consumirão os snapshots para
seleção/precedência. NEG-35 calculará entrada, parcelas e centavos; NEG-36 cuidará
do calendário; NEG-37 combinará verificações; NEG-43 tratará a expiração efetiva.

A su?te de integra??o aprovou todos os testes, mas a remo??o do banco de testes
no teardown emitiu PytestWarning com OperationalError por statement timeout.
O mesmo aviso foi documentado no NEG-29. N?o ? contado como teste falho,
nem sua remo??o ? apresentada como conclu?da sem aviso.

A execu??o completa posterior aprovou tamb?m o teardown sem avisos.
PaymentLimits e PaymentTerms atingiram 100% de cobertura na su?te completa,
incluindo ramifica??es. Containers dedicados foram removidos ap?s a valida??o.
