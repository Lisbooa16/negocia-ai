# NEG-44 — Histórico autorizado

Uma linha do tempo comercial por sessão, append-only, ordenada por seq, separada
de AuditEvent. Catálogo inclui abertura, elegibilidade com motivo, gerações,
supersessão, expirações materializadas, encerramento e handoff. Referências técnicas
de ator/canal vêm da autenticação. Sem CPF, token/digest, orçamento, valores,
transcrições, termos privados ou texto livre nos eventos.

GET consumer/negotiations/{id}/history/ reautentica credencial, tenant, customer e
visibilidade atual da dívida. Sessão terminal própria é legível se dívida continua
OPEN/cadeia ativa; não amplia NEG-25. GET tenants/{tenant_id}/negotiations/{id}/history/
exige negotiation:history:read para Manager/Operator e Membership atual, sem bypass
superuser. Staff não abre sessão nem emite consentimento. Respostas distintas:
consumidor não recebe IDs de staff/credencial/auditoria; staff recebe somente
actor_kind/correlation_id adicionais.

Cursor `after=seq`, `limit` 1..100; SQL escopado, limite+1, sem COUNT/histórico integral
ou N+1. Índice unique(session,seq) atende paginação. Novas inserções não deslocam
cursor. Quota Redis atômica existente (120/principal e 300/origem por300s), namespace
com identidade staff separada; rede precede locks, reautorização obrigatória depois.
Fail closed, Retry-After, no-store/private, Vary Cookie. Leitura auditada na transação.

Migrations audit 0020 e negotiation 0011: motivos allowlist, evento de expiração
único por revisão. FKs compostas e imutabilidade de eventos já existem. Lock global:
Tenant → ramo Consumer(Customer,Verification,Grant,ConsumerSession) ou
Staff(User,Membership) → Debt/saldo → políticas/versões → NegotiationSession →
decisões/revisões/opções/eventos/idempotência → Audit. IDs equivalentes ordenados.
Tenant serializa writers compatíveis; não há rede em transações de negócio.

269 testes de negociação aprovados em 35,35 s (unitários+integração), sem aviso.
Medição Windows com PostgreSQL 17 real: histórico 1/100/1000 eventos utiliza 14 queries
em todos os casos, latências 0,061004/0,044193/0,049836 s. Não é SLA. Testes incluem
revogação, paginação, ausência de IDs internos e Membership atual Manager/Operator.
Fluxo e2e completo adicionado para abertura/retomada, elegibilidade, initial/counter,
supersessão, nova credencial, replay, handoff, close e histórico/auditoria.

Pendentes de aceite integral: matriz completa de ambas ordens concorrentes,
upgrade populado/reverse/reapply, quotas HTTP específicas com Redis indisponível,
coverage final, Docker smoke e CI. NEG-45/46/47, portal54/55 e canais58/59/60
permanecem fronteiras futuras. Nenhuma integração real ou liberação pública.
