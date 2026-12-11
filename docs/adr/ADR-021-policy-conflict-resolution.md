# ADR-021 — Resolução de conflitos entre políticas

Data: 11/12/2026. Status: aceita para implementação na NEG-32.

## Decisão

`PolicyResolver.resolve(PolicyCandidateSet) -> PolicyResolution` é um serviço
puro. Revalida o contrato do NEG-31 e percorre os candidatos em O(n), comparando
lexicograficamente `(escopo específico, prioridade)`. Carteira vence credor,
independentemente da prioridade numérica (0–1000). Contabiliza os candidatos
empatados na maior classificação; dois ou mais representam conflito mesmo com
termos idênticos. UUID, versão, publicação e benefícios nunca desempatarão.
Não ordena, modifica ou combina candidatos. Não consulta relógio, configurações,
Django, Redis ou serviços externos.

| Candidatos vigentes e compatíveis | Resultado |
| --- | --- |
| Nenhum | NO_APPLICABLE_POLICY |
| Credor 1000; carteira 0 | Carteira 0 selecionada |
| Carteira 50; carteira 80; credor 900 | Carteira 80 selecionada |
| Carteira 80; carteira 80; credor 900 | POLICY_CONFLICT |
| Credor 50; credor 50; credor 80 | Credor 80 selecionado |
| Somente credor 50 | Credor 50 selecionado (fallback) |
| Dívida fora das pré-condições do NEG-31 | DEBT_NOT_ELIGIBLE, motivo preservado |

Carteiras incompatíveis, desabilitadas, expiradas ou futuras não entram no
conjunto do NEG-31. Somente sua ausência permite fallback para o mesmo credor.
Conflito de carteira nunca permite fallback. Não existe política global implícita.

## Contratos

`PolicyResolution` é frozen/slotted e valida status, contexto, candidato e motivo:
SELECTED exige contexto e um candidato válido, sem motivo; ausência e conflito
exigem contexto, motivo enumerado correspondente e nenhum candidato;
inelegibilidade preserva `DebtIneligibilityReason` e contexto ausente do NEG-31.
Estruturas inconsistentes geram `InvalidPolicyError`, nunca conflito comercial.

O contexto tipado disponibiliza `tenant_id`, `debt_id`, `creditor_id`,
`portfolio_id`, `as_of`, `business_date`, `balance_version`. O candidato preserva
`policy.id`, `policy_version.id`, `policy_version.version`, `scope`,
`policy_version.priority`, `policy_version.terms` e `policy_version.criteria`.
Os termos completos e seus DiscountLimits/PaymentLimits não são reconstruídos.
Contexto e candidato não aparecem no repr da resolução.

## Composição e autorização

A entrada interna é `ResolveApplicablePolicy(repository).execute(context, debt_id)`.
O port `PolicyResolutionRepository` exige resolução auditada; application não
importa Django. O adapter usa `authorized_operation(..., "policy:resolve", write=True)`
para revalidar Tenant → User → Membership, e chama o FindApplicablePolicies existente
antes de resolver e auditar. Manager e Operator possuem `policy:resolve`.
ConsumerContext, ator ausente, tenant suspenso e staff/superuser sem Membership
não autorizam a operação. Contexto construído pelo caller não prova acesso.

A composição mantém intencionalmente a autorização interna do NEG-31. O custo
adicional é fixo, nunca por candidato. A liberação de seu savepoint não libera
os locks PostgreSQL da transação externa. O lock Tenant-first serializa os
escritores relevantes; não são necessários novos locks de recursos nem ordem
inversa. A resolução e o INSERT obrigatório precedem o commit responsável.
Um consumidor com transação externa controla a durabilidade final e o rollback.
Não se promete commit independente ao devolver o snapshot nesse caso.

O único relógio comercial é o do NEG-31; sua proteção contra relógio anterior a
`max(debt.updated_at, snapshot.occurred_at)` permanece intacta. O timestamp do evento
é próprio da auditoria. Não há rede dentro da fronteira comercial.

## Auditoria e migração

`policy.resolve` registra exatamente um evento obrigatório por resultado normal:
SELECTED → SUCCESS, target POLICY_VERSION com UUID da versão vencedora;
NO_APPLICABLE_POLICY, POLICY_CONFLICT e DEBT_NOT_ELIGIBLE → DENIED, motivo
homônimo e target DEBT comprovadamente carregado no tenant autorizado.
Todos exigem STAFF verificado e tenant. O motivo financeiro específico permanece
no resultado do domínio. Não se fabrica contexto financeiro para inelegibilidade.

Um correlation_scope preserva o identificador existente ou estabelece um único
identificador por operação. Metadata continua no catálogo estrito existente,
apenas source=INTERNAL; a extensão opcional foi avaliada e não adotada nesta entrega.
Consequência: o evento SUCCESS identifica a versão, mas não armazena diretamente
a dívida/balance_version/as_of. Consumidores futuros que precisem dessa ligação
persistente deverão introduzir metadata tipada e restrita ou seu próprio snapshot.
Não são registrados saldos, nomes, CPF, referências, prioridades, descontos,
termos, payloads ou listas de candidatos empatados.

Falha de auditoria obrigatória impede qualquer resultado e propaga
AuditUnavailableError. Falhas financeiras, de histórico e banco propagam sua
exceção; após rollback, o adapter tenta FAILURE/PERSISTENCE_FAILURE sem afirmar
ator, tenant ou recurso. Auditoria secundária não mascara a falha original e é
omitida quando a transação externa já está marcada para rollback. Não há SUCCESS
fora da transação.

A correção P2 do PR #23 audita também as negações da entrada interna após a saída
da fronteira autorizada e o rollback de seu bloco/savepoint. AccessDeniedError usa
`access.denied` com MEMBERSHIP_DENIED ou ROLE_DENIED, conforme o motivo controlado;
DebtNotFoundError usa RESOURCE_NOT_FOUND_OR_OUT_OF_SCOPE. Contexto ausente ou
inválido usa INVALID_CONTEXT. Contexto sem ator usa MEMBERSHIP_DENIED.
Todas preservam o Correlation ID, sem atribuir ator, tenant ou target: os dados
recebidos do caller não comprovam acesso. Dívida inexistente e externa mantêm a
mesma exceção/mensagem e o mesmo formato auditado sem identificação do recurso.
Não são resultados comerciais policy.resolve.

A validação do TenantContext e do ator foi centralizada no adapter, dentro do
escopo de correlação e do tratamento de negações. O caso de uso delega essa
responsabilidade ao port auditado, sem importar infraestrutura. Isso permite que
contextos inválidos/sem ator também sejam auditados pela entrada pública interna,
em vez de falharem antes do adapter. O contrato do port exige validação antes de
consultar recursos e revalidação de autorização sob locks; nenhuma checagem de
segurança foi removida da fronteira responsável.

O helper best-effort compartilhado não escreve se connection.needs_rollback;
falta de serviço/INSERT ou exceção inesperada do writer não substitui a exceção
original. Com transação externa saudável, a auditoria permanece sujeita ao commit
desse caller. Os quatro resultados comerciais continuam com auditoria mandatory,
sem mudança de catálogo, constraints ou migrations.

A migration aditiva 0014 atualiza catálogo e audit_valid_result e adiciona
`audit_policy_resolution_identity`; mantém audit_reason_presence,
audit_valid_target e audit_valid_actor. O domínio replica as invariantes.
Rollback da aplicação é possível mantendo o catálogo ampliado. Reverter o catálogo
com novos eventos pode falhar: não apagar histórico para viabilizar downgrade.
Reverse/reapply só é suportado em banco compatível sem eventos do novo catálogo.

## Verificação e consequências

Testes cobrem permutações, adulteração estrutural, isolamento multi-tenant,
autorização, snapshots, fallback, ausência, conflitos, rollback e falha obrigatória
em todos os resultados. Corridas usam conexões independentes, Events e
pg_stat_activity, com ambas as ordens de commit para saldo, publicação,
desabilitação, credor, carteira, tenant e Membership. Regressões pausam após
selecionar e antes de auditar, comprovando escritores bloqueados e liberação por
commit ou rollback de auditoria falha. Constraints são testadas com SQLSTATE 23514
e nome exato. Banco vazio, upgrade populado e reverse/reapply são verificados.

O limite de 1000 políticas, consulta em lote, validação de histórico e ausência
de N+1 do NEG-31 continuam vigentes. Medições locais estão em NEG-32-entrega.md;
não constituem SLA. Tenant-first implica serialização de operações no mesmo tenant.

Nenhuma tabela de resolução, endpoint ou cache de vencedora foi criado. Este
snapshot prepara NEG-39/40/41/43/46, mas não substitui elegibilidade definitiva,
Pricing Engine ou autorização no commit de uma oferta/acordo. Cada futura mutação
precisa revalidar identidade, política, saldo e demais pré-condições.

## Exemplos executáveis

```powershell
uv run pytest tests/unit/policy/test_resolution.py -q
uv run pytest tests/integration/policy/test_resolution.py -q
uv run pytest tests/integration/policy/test_resolution_concurrency.py -q
uv run pytest tests/integration/policy/test_resolution_audit_constraints.py -q
```

Exemplo de composição interna (contexto administrativo já disponível):

```python
from modules.policy.application.use_cases.resolve_applicable_policy import ResolveApplicablePolicy
from modules.policy.infrastructure.repositories.django_policy_resolution_repository import (
    DjangoPolicyResolutionRepository,
)

resolution = ResolveApplicablePolicy(DjangoPolicyResolutionRepository()).execute(context, debt_id)
if resolution.selected is not None:
    limits = resolution.selected.policy_version.terms.discount_limits
    payment = resolution.selected.policy_version.terms.payment_limits
```
