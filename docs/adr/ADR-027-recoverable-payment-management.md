# ADR-027 — Pagamentos recuperáveis e fatos financeiros imutáveis

Data: 14/12/2026. NEG-8, NEG-50 a NEG-53. Complementa ADR-015, 022, 025 e 026.

## Decisão e fronteiras

O gateway definitivo, sua conta comercial e as regras operacionais não foram
aprovados. A composição runtime usa UnavailablePaymentGateway,
UnavailableTransactionReader, UnavailableChargePolicy e UnavailableEventPublisher.
O callback HTTP responde 503; não existe assinatura universal inventada, seletor
de fake por configuração, QR sintético público ou habilitação financeira por flag.
NEG-25 permanece fechado. As implementações sintéticas ficam em tests.

PaymentGateway cria/consulta cobranças. PaymentWebhookVerifier verifica bytes
originais e cabeçalhos conforme contrato específico. PaymentTransactionReader
consulta fatos confirmados. DTOs frozen validam identidade, UTC, BRL e Money.cents
exatos. Não há conversão de float, arredondamento adicional ou alteração do
exato/pagável/ajuste e cronograma do NEG-7. Valor e recebedor nunca vêm do cliente.

FinancialAccount fixa titularidade provedor/conta por tenant/credor; uma FK composta
vincula versões imutáveis FinancialConfiguration a essa titularidade. Capabilities
exigem criação idempotente, busca por referência, conta, transação estável, consulta
financeira, autenticidade e semânticas documentadas de expiração/retentativa.
Somente referências `env:NOME_DA_VARIAVEL` são aceitas nesta implementação; nenhum
segredo é materializado pela aplicação atual ou persistido nessas entidades.
Secret manager ou outro formato exigirá adapter específico aprovado. Rotacionar
configuração não altera cobranças antigas nem a conta de sua emissão.

Não existe adapter HTTP financeiro: não há endpoint externo presumido nem URL
arbitrária. Um adapter futuro deverá estabelecer allowlist de destinos, recusar
redirecionamentos não autorizados, limitar corpos/timeouts e resolver segredos
fora das transações. Estes requisitos são gates da integração real, não garantias
atribuídas a um fornecedor ainda desconhecido.

## Emissão e recuperação

Uma transação Tenant-first reautentica a cadeia NEG-25, valida titularidade,
visibilidade financeira, acordo, parcela, projeção, regra de emissão e configuração.
Reserva PaymentCharge/CREATING, comando canônico e chave externa UUID estável,
auditoria e evento/outbox. Replay reautentica antes de consultar o comando e não
emite novamente. O escopo é tenant/customer/installment/CREATE/key.

Uma segunda transação adquire trabalho persistido por UUID de tentativa/lease de
60 segundos. A chamada query/create acontece em autocommit, fora de locks.
Consulta sempre precede criação; ausência autoritativa e capability idempotente
são necessárias para enviar a mesma chave. A finalização readquire Tenant-first,
valida resultado e elegibilidade e confere a tentativa. Resposta antiga não
sobrescreve confirmação nem tentativa posterior. Expiração solicitada e confirmada
são distintas: apenas a validade confirmada permite apresentar código Pix.

Timeout, conexão interrompida e resposta perdida mantêm resultado ambíguo e reserva
impeditiva. Rejeições também permanecem conservadoramente bloqueadas; não existe
contrato aprovado de liberação/substituição. O índice parcial cobre `blocking=true`,
e uma check mantém essa flag verdadeira inclusive em EXPIRED/CANCELLED/FAILED.
Um lease vencido autoriza adquirir trabalho, nunca comprova ausência de cobrança.

A recuperação de emissão tem até oito tentativas próprias. A consulta financeira
usa PaymentQueryRecovery com orçamento, agenda, lease e token independentes,
backoff de `min(3600, 30 * 2**attempts)` segundos e próxima execução persistida.
Esgotamento exige investigação operacional. Não há reset automático ou nova chave.
CREATING abandonada, crash após efeito externo e rollback de finalização continuam
consultáveis pela mesma referência. A API controla indisponibilidade e nunca expõe
código de resultado inválido, obrigação inelegível ou cobrança ambígua.

Matriz de transição de cobrança (inclui permanência no estado):

| Origem | Destinos aceitos |
| --- | --- |
| CREATING | Todos os estados |
| UNKNOWN | UNKNOWN, PENDING, CONFIRMED, EXPIRED, FAILED, CANCELLED |
| PENDING | PENDING, UNKNOWN, CONFIRMED, EXPIRED, CANCELLED |
| CONFIRMED | CONFIRMED |
| EXPIRED | EXPIRED, CONFIRMED |
| CANCELLED | CANCELLED, CONFIRMED |
| FAILED | FAILED, CONFIRMED |

O domínio valida UUIDs, versão e relógio monotônico. A matriz permite reconhecer
dinheiro tardio; ela não autoriza uma alocação nem substituição de cobrança.

## Inbox, conciliação e alocação

A fronteira interna receive_webhook chama o verifier fora de transações. Só aceita
VerifiedEvent vinculado à configuração selecionada pelo servidor. receive é um port
interno confiável, não endpoint de confirmação. O adapter HTTP público continua
indisponível até autenticação e quotas específicas do fornecedor serem aprovadas.
O corpo do callback é limitado a 64 KiB, sem desabilitar CSRF globalmente.

O recebimento persiste representação normalizada mínima, fingerprint SHA-256,
identidade provedor/conta/evento, UTC, correlation ID e auditoria antes de devolver
aceitação ao chamador interno. Segredos, assinatura reutilizável, PII e payload bruto
não são guardados. Mesmo evento/conteúdo devolve o ID original. Conteúdo divergente
persiste incidente/evento sem sobrescrever evidência, e retorna conflito.

Três unicidades independentes protegem evento externo, identidade financeira e
alocação. PaymentTransaction é append-only e vincula-se aos fatos normalizados da
inbox por FK/trigger. Dois eventos da mesma transação conservam um fato financeiro;
duas transações distintas conservam ambos os fatos, com no máximo uma alocação.

Uma transação Tenant-first faz correlação, fato, decisão imutável, alocação integral,
PAID, estado da cobrança, AgreementLifecycle, hold de quitação, eventos, outbox e
auditoria. Falha reverte todos os efeitos dessa fase; o recebimento anterior continua
durável. DONE de evento confirmado exige conciliação no commit. PAID exige alocação
do mesmo tenant/acordo/parcela/instante; alocação exige valor exato e fato BRL.

Sem correlação, fato e decisão PENDING/UNKNOWN_CHARGE permanecem persistidos; decisões
posteriores são novas linhas, nunca sobrescritas. Tentativas/next_attempt_at limitam
trabalho; a oitava falha vira BLOCKED. Pagamentos parciais, excedentes, de identidade
incompatível, em acordo terminal/suspenso e duplicados viram divergências estruturadas.
Não há saldo residual, realocação ou reembolso automático. Estorno é evidência
separada, com divergência; conserva pagamento, alocação e estado histórico.

Consulta financeira tem lease e tentativas persistidas em PaymentQueryRecovery.
Esgotar emissão não impede consulta. A geração de consulta esgotada pode ser
retomada pelo comando restrito resume_payment_query, com referência de autorização
e operador, geração esperada, lease vencido, auditoria e registro PaymentQueryResume
append-only. Não se modifica cobrança, chave ou fato financeiro. O acesso restrito
ao runtime é a autoridade operacional; referências externas não são verificadas
automaticamente em sistemas de tickets. Seus resultados
passam por receive/process, o mesmo caminho do webhook. Nem falta de callback nem
status genérico do gateway são prova suficiente de quitação.

## Acordo, vencimentos e gate pós-quitação

PersistedPaymentAuthority deriva evidências das alocações e decisões persistidas;
OverdueAuthority usa evento de atraso com regra vinculada. O serviço NEG-48 é a única
fronteira de transição de Agreement. Seu default indisponível continua intacto.
Quitação exige todas as obrigações alocadas e ausência de divergência impeditiva.
Sem regra de tolerância válida, não há ativação/regularização automática de acordo
parcialmente pago. Uma obrigação paga não regulariza atrasos restantes.

SettlementHold registra acordo, dívida, versão de saldo e alocação que comprovou a
quitação. Um gate adicional consulta esse hold sob o mesmo Tenant-first ao abrir
sessão e avaliar elegibilidade/gerar ofertas/aceitar. ActiveAgreementLookup preserva
NONE para SETTLED. A dívida não é baixada. Não existe operação de remoção do hold:
liberação futura requer contrato aprovado de reconciliação do saldo original.

InstallmentPaymentState é projeção separada do cronograma. Inicialização usa os
termos imutáveis sob Tenant-first, leitura em lote e bulk_create dos ausentes,
sem inventar pagamentos legados. AgreementCreated pode inicializar a mesma projeção
por consumidor com receipt durável e deduplicado.

ApprovedTolerance é vínculo imutável por acordo com regra/versão, autoridade
declarada de aprovação, vigência, dias e semântica inclusiva/exclusiva explícitos.
Não há endpoint ou comando que fabrique aprovação. Somente integração operacional
aprovada poderá provisionar tais vínculos. Sem regra: estado permanece intacto,
e o lote reporta indisponibilidade. Datas usam BUSINESS_TIME_ZONE; timestamps UTC.

O scheduler seleciona uma página por cursor UUID, fora de locks globais. Cada
obrigação readquire Tenant-first e revalida estado/fatos. Qualquer cobrança ainda
impeditiva ou inbox pendente/divergência exige reconciliação; expiração local não
prova ausência de pagamento. PENDING→OVERDUE incrementa versão uma vez, preserva
regra e emite auditoria/outbox atomicamente. PAID não regride. Não há juros, multa,
quebra, cancelamento ou notificação externos.

## Outbox e integridade física

O envelope original AgreementCreated é reutilizado. PaymentOutbox estende o padrão
para eventos financeiros versionados com referências mínimas. OutboxDelivery separa
estado de entrega da evidência imutável: aquisição/finalização transacionais,
publicação fora de locks, UUID de tentativa, lease de 60 s, oito tentativas e backoff.
Timeout pode significar entrega; o destino precisa deduplicar por ID do envelope.
Não há promessa de exactly-once distribuído. OutboxReceipt protege o consumidor
local de AgreementCreated. Publicação externa padrão permanece indisponível.

PostgreSQL fornece FKs compostas imediatas, unicidades parciais, checks de estados,
valores e motivos, e triggers append-only. Verificações diferidas no commit ligam
PAID/alocação, fato/auditoria/outbox e DONE/conciliação. Estas invariantes entre
tabelas não são atribuídas a CHECKs isolados. As migrations são aditivas; reversão
que descartaria configuração, fatos ou receipts é recusada. Rollback operacional
preserva schema e histórico e usa correções para frente.

## Operação e limites

Após a segunda revisão, PaymentConsolidationWork registra uma intenção durável e
única por acordo. Pagamentos exatos tentam consolidar imediatamente; encerramento
de evento relevante reenfileira a avaliação no mesmo commit da inbox. O comando
recover_payments consolidations retoma trabalhos pendentes por página/cursor sob
Tenant-first, com revalidação de alocações, pendências, divergências e tolerância.
Não realiza rede. Falhas preservam o trabalho; bloqueios explícitos reagendam para
60 segundos. A migration 0016 enfileira acordos antigos integralmente alocados.

Transições continuam exclusivas de AgreementLifecycle e PersistedPaymentAuthority.
A chave técnica da transição deriva de acordo/versão/alvo; a evidência continua
sendo uma alocação real, permitindo reavaliar com a mesma evidência sem reutilizar
incorretamente uma chave de comando anterior. Quitação, hold, auditoria, evento e
conclusão do trabalho são atômicos. Terminais não reabrem, e reexecução não duplica
quitação/hold. Identidade do trabalho tem FK composta e guard imutável; reversão que
perderia trabalho persistido é recusada. Não há endpoint público de consolidação.

Não há scheduler/broker existente a reutilizar. Comandos internos limitados e
recuperáveis permitem integração futura com cron, systemd timer ou scheduler da
plataforma, sem introduzir Celery. Retomar cursores por fluxo; reiniciar varredura
quando uma passagem terminar. O cronograma tem no máximo 25 obrigações; nenhuma
consulta materializa todo o histórico financeiro em Python.

Serialização por tenant reduz paralelismo dentro de um cliente. Recebimentos com
referência conhecida bloqueiam sua obrigação/acordo. Referências desconhecidas
bloqueiam conservadoramente o credor da conta verificada, sem afetar outros credores.
A avaliação effective_overdue é comum ao scheduler e à consolidação. Data vencida
ambígua não autoriza atraso; divergência anterior impede quitação sem reverter o
último pagamento válido. Conta/credor/referência/ID externo são conferidos em todos
os eventos. Os orçamentos independentes são limitados; a integração real deverá
dimensionar polling, alertas e capacidade sem ampliar garantias do fornecedor.
SQL privilegiado pode desabilitar triggers; não há RLS/WORM nem alegação de
conformidade jurídica/bancária/LGPD integral. Evidência mínima é preservada sem purge
até decisão aprovada de retenção. Ver runbook e relatório NEG-8 para evidências.
