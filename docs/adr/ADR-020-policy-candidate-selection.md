# ADR-020 — Seleção de candidatos de políticas

Status: aceito para NEG-31. Base: develop `9573b2f` (PR #21 / NEG-30 integrado).

## Contrato

Debt Management fornece os dados financeiros persistidos ao Policy Engine.
`FindApplicablePolicies(repository).execute(context: TenantContext, debt_id: UUID)`
retorna `PolicyCandidateSet`. Outros seletores e valores não são aceitos como
autoridade. O port `PolicyCandidateRepository.find_for_debt` retorna o DTO, nunca
QuerySet. O domínio permanece Python puro. Não há endpoint ou cache de seleção.

`PolicySelectionContext` é frozen/slotted: tenant, debt, creditor e portfolio UUID;
saldo Decimal positivo e exato (oculto no repr); Currency.BRL; versão financeira
positiva de 64 bits; vencimento e data comercial como date; instante UTC aware.
`overdue_days` é derivado: `max(0, (business_date - due_date).days)`.
Vencimento futuro resulta em zero dias; isso não autoriza negociação.

`PolicyCandidate` preserva root imutável, versão imutável e PolicyScope
CREDITOR/PORTFOLIO, incluindo IDs, prioridade, terms, criteria e vigência.
`PolicyCandidateSet` contém tuple de candidatos e status FOUND,
NO_APPLICABLE_POLICY ou DEBT_NOT_ELIGIBLE. O último exige razão enumerada e
context=None: dívida encerrada pode ter saldo zero, incompatível com o contexto
de seleção positivo. Resultados normais exigem contexto. São rejeitados IDs
repetidos, escopos incompatíveis, versões fora de vigência ou de outro contexto
e contradições entre status, candidatos e razão. Ordem por UUID não é precedência.

## Autorização, integridade e fronteira

Manager e Operator recebem `policy:candidates:read`. Actor é obrigatório.
`authorized_operation(..., write=True)` refaz ResolveAuthenticatedContext sob
locks Tenant → User → Membership, mantidos até construir o resultado. Não há
bypass de staff/superuser ou uso de ConsumerContext. Tenant suspenso falha na
autorização. Construção manual de TenantContext não estabelece acesso.
`write=True` solicita locks; a permissão continua sendo de leitura.
Não há evento de seleção bem-sucedida nem logs de saldos/termos/PII.

Debt é consultada por tenant e ID, com select_related de creditor, portfolio,
contract e customer. Ausente e outro tenant geram o mesmo DebtNotFoundError.
As relações de tenant/credor são verificadas antes das pré-condições; as FKs
compostas PostgreSQL existentes continuam ativas. Corrupção gera
FinancialStateUnavailableError, nunca ausência de políticas.

O último DebtBalanceVersion do mesmo tenant/dívida, ordenado por version,
deve coincidir com balance_version, outstanding_amount, currency e status da
projeção. Snapshot ausente ou incompatível falha sem correção e sem resultado
parcial. Credor/carteira inativos, dívida não OPEN, saldo não positivo ou moeda
não BRL retornam DEBT_NOT_ELIGIBLE com motivo controlado. Financeiro inconsistente
continua sendo erro mesmo quando a dívida também falha nas pré-condições.

O relógio Callable[[], datetime] é capturado uma vez após os locks e leituras
financeiras. UTC governa vigência; ZoneInfo(settings.BUSINESS_TIME_ZONE) governa
data comercial. A configuração existente é America/Sao_Paulo.
Em 2026-12-11T02:59:59Z a data é 10/12; em 03:00:00Z passa a 11/12.
Relógio inválido ou anterior à atualização da política gera indisponibilidade.
Após validar o instante UTC, exige-se também
`as_of >= max(debt.updated_at, snapshot.occurred_at)`. Regressão em relação a
qualquer timestamp financeiro gera FinancialStateUnavailableError antes do
matching e de qualquer retorno normal de inelegibilidade. Igualdade é permitida;
não há fallback para snapshot antigo. Locks garantem a leitura coerente, mas
não corrigem regressão do relógio. Essa proteção atende ao P2 do review do PR #22.

## SQL e semântica temporal

1. Selecionar roots enabled do tenant/credor, carteira exata ou portfolio NULL.
2. Duas subqueries correlacionadas anotam latest_version_id e publication_id.
   A segunda usa status PUBLISHED, effective_from <= as_of, ORDER BY
   effective_from DESC LIMIT 1, aproveitando o índice parcial de publicação.
3. LIMIT 1001 sobre roots detecta excesso do limite de 1000 políticas relevantes
   antes de carregar versões. Drafts/futuras/expiradas entram no limite e validação.
4. Duas consultas SQL de integridade usam LAG particionado por policy_id:
   cronologia de criação sobre todo histórico; ordem de início e publicação sobre
   publicações. O filtro de inconsistências com referências às janelas fica na
   consulta externa gerada pelo ORM. O código extraído é compartilhado com NEG-28.
   Constraints de linha e relacionais existentes preservam invariantes do domínio.
5. Uma consulta por IDs hidrata no máximo duas versões por root: latest para
   validação do agregado e publicação selecionada. Não se hidrata todo histórico.
6. Só então verificar expiração semiaberta [effective_from, effective_until) e
   SelectionCriteria.matches, com quatro limites inclusivos e None ilimitado.

Publicação futura e draft não substituem publicação iniciada. Publicação iniciada
expirada ou incompatível não permite recuperar versão anterior. Políticas gerais,
específicas e prioridades iguais coexistem; nenhuma vencedora é escolhida.

Não há autorização nem consulta individual por candidato. A quantidade de queries
é independente do número de candidatos; custo SQL e resultado crescem com o volume.
Índices existentes policy_scope_idx, policy_enabled_idx, policy_version_unique e
pv_published_start_unique são reutilizados; sem migration. Medições e comandos
reais estão no relatório de entrega.

Esboço SQL simplificado, com parâmetros vinculados pelo ORM:

```sql
SELECT p.*,
  (SELECT v.id FROM policy_negotiationpolicyversion v
   WHERE v.tenant_id = p.tenant_id AND v.policy_id = p.id
     AND v.status = 'PUBLISHED' AND v.effective_from <= %(as_of)s
   ORDER BY v.effective_from DESC LIMIT 1) AS publication_id
FROM policy_negotiationpolicy p
WHERE p.tenant_id = %(tenant_id)s AND p.creditor_id = %(creditor_id)s
  AND p.enabled AND (p.portfolio_id IS NULL OR p.portfolio_id = %(portfolio_id)s)
ORDER BY p.id LIMIT 1001;
```

## Concorrência e consequências

Tenant-first serializa escritores normais do mesmo tenant: atualização de saldo,
publicação, enabled, estados de credor/carteira/tenant e Membership. Locks adicionais
de joins não são adquiridos pela seleção. Nenhuma rede ocorre na transação.
Testes PostgreSQL usam conexões independentes, Events e pg_stat_activity para
comprovar bloqueio nas duas ordens de commit; tenants distintos são independentes.
A desvantagem é contenção entre operações do mesmo tenant, já assumida no NEG-28.
SQL privilegiado que ignore o protocolo não recebe garantia de snapshot coerente.

O conjunto pode ficar obsoleto após a transação. NEG-32 deve compor resolução e
auditoria na mesma fronteira (por exemplo, authorized_operation externa; atomic
aninhado mantém locks até o commit externo). O DTO não é credencial permanente.
NEG-39 avaliará elegibilidade definitiva. Ofertas futuras revalidarão estado
financeiro e políticas em sua própria operação.

## Exemplos reproduzíveis

Em `uv run python manage.py shell`, substitua pelos IDs reais de dívida e Membership:

```python
from uuid import UUID
from modules.tenancy.application.tenant_context import TenantContext
from modules.policy.application.use_cases.find_applicable_policies import FindApplicablePolicies
from modules.policy.infrastructure.repositories.django_policy_candidate_repository import (
    DjangoPolicyCandidateRepository,
)

context = TenantContext(UUID("<tenant-uuid>"), actor_id=123)
result = FindApplicablePolicies(DjangoPolicyCandidateRepository()).execute(
    context=context,
    debt_id=UUID("<debt-uuid>"),
)
# result.status; result.context; result.candidates (tuple)
```

Exemplo puro executável, sem banco:

```python
from datetime import date
from decimal import Decimal
from modules.policy.domain.selection_context import calculate_overdue_days
from modules.policy.domain.selection_criteria import SelectionCriteria

assert calculate_overdue_days(due_date=date(2026, 12, 1), business_date=date(2026, 12, 11)) == 10
assert SelectionCriteria(30, 90, Decimal("1000"), Decimal("5000")).matches(
    overdue_days=30,
    outstanding_amount=Decimal("4500"),
)
```

Regressões e medições reproduzíveis com PostgreSQL 17 e Redis 7.4:

```powershell
$env:TEST_DATABASE_URL = "postgresql://negocia:synthetic-neg31@127.0.0.1:55431/negocia_neg31"
$env:TEST_REDIS_URL = "redis://127.0.0.1:56331/15"
# Serviços de teste PostgreSQL 17 e Redis 7.4 devem estar disponíveis nessas portas.
# A credencial acima é exclusivamente sintética; ajuste para seu ambiente isolado.
uv run pytest tests/unit/policy/test_candidates.py
uv run pytest tests/integration/policy/test_candidates.py tests/integration/policy/test_candidate_concurrency.py tests/integration/policy/test_candidate_integrity.py
uv run pytest tests/integration/policy/test_candidate_financial_clock.py
uv run pytest tests/integration/policy/test_candidates.py -k query_count -s
```
