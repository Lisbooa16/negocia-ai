# NEG-38 — Sessão persistente

## Objetivo e contratos

Sessão independente da credencial, identidade estável tenant/customer, uma sessão
operacional por dívida, TTL absoluto de sete dias. Nova credencial autorizada
retoma a mesma sessão. GET não materializa expiração; START terminaliza sessão
expirada antes de criar outra, na mesma transação. CLOSE aceita versão esperada.
Chaves UUID técnicas em Idempotency-Key; replay exige reautenticação atual.

POST consumer/debts/{debt_id}/negotiations/, GET consumer/negotiations/{id}/,
POST consumer/negotiations/{id}/close/. Prefixo /api/v1/. Payload start vazio;
close recebe somente expected_session_version. Canal PORTAL deriva da fronteira
autenticada; nunca é aceito do cliente. Staff não abre sessão de consumidor.

## Arquitetura e banco

Domínio puro `domain/session.py`; casos de uso tipados `application/sessions.py`;
adapter ORM `infrastructure/sessions.py`; interfaces DRF separadas. Auditoria
negotiation.start/read/close/expire no catálogo existente; eventos comerciais
SESSION_OPENED, SESSION_CLOSED e SESSION_EXPIRED separados da auditoria.

Migrations aditivas negotiation 0001/0002, audit 0015/0016. Unique parcial por
dívida operacional; FKs compostas tenant/debt/contract/customer/verificação e
session/event/command, validadas, NOT DEFERRABLE, RESTRICT. Eventos e comandos
protegidos por trigger append-only. Seq alocada sob lock; rollback não deixa gaps.
SQL privilegiado ainda pode desabilitar triggers; não há RLS.

Locks: Tenant → Customer → Verification → Grant → ConsumerSession → Debt →
NegotiationSession → Event/Command → Audit. Staff usa Tenant → User → Membership
antes de recursos financeiros; os dois ramos não se impersonam. Operações
administrativas anteriores continuam serializadas no mesmo lock Tenant. Sem rede
durante locks. Futuras políticas ficam entre Debt e NegotiationSession.

Idempotência: unique tenant/customer/debt/operação/chave; intenção SHA-256 de UUID
e versão técnica, sem orçamento, segredo ou PII. Replay comercial não cria evento.
Auditoria de acesso/replay continua obrigatória. Falha de auditoria reverte tudo.

## Validação real

21 testes novos aprovados em PostgreSQL 17/Redis 7.4 (22,12 s), incluindo 12
unitários sem serviços e 9 integrações. Cenários: troca de credencial, revogação,
A1/A2/B1, cadeia inativa, concorrência com conexões/barreira, expiração exata,
close/replay/conflito, rollback, SQL constraints/catálogo, CSRF e allowlist HTTP.
Django check, migrations check e OpenAPI validate --fail-on-warn aprovados.
Mypy após fundação: 368 arquivos sem erros. Ruff aprovado.

Primeira execução encontrou hidratação de enum e catálogo de negações incompletos;
ambos corrigidos e os 21 testes repetidos com sucesso, sem enfraquecer testes.

## Pendências e riscos

Ainda não constitui aceite integral: matriz completa de concorrência, quotas reais
específicas, migração populada/reverse/reapply e regressão completa pendentes.
CI dos três jobs e Docker smoke do SHA final pendentes. Não há PR ainda.
Histórico paginado e permissão de consulta staff serão completados em NEG-44.
O lock Tenant serializa trabalho do tenant; TTL configurável 1..31536000 segundos.
