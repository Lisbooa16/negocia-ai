# NEG-8 — Runbook operacional

Esta entrega não habilita Pix, callback de fornecedor, conta comercial ou destino
externo de eventos. O acesso público NEG-25 permanece fechado. Não agendar emissão
financeira real antes de integração oficial, homologação, conta e regras aprovadas.
Os comandos atuais falham fechado nas integrações externas; não usar um fake para
resolver indisponibilidade. Use somente ambiente dedicado e credenciais aprovadas.

## Inspeção e recuperação limitada

Leitura operacional exige acesso restrito a IDs técnicos, estados, tentativas,
idade do backlog, failure_code e correlation_id. Não copiar códigos Pix completos,
tokens, credenciais, CPF, assinaturas ou payloads brutos para logs/tickets/métricas.
Configuração e inspeção financeira não têm endpoint staff genérico nesta entrega.
Não oferecer edição manual de estados no banco como procedimento de recuperação.

Comandos internos, com o settings/ambiente apropriados:

```sh
python manage.py recover_payments projections --limit 100
python manage.py recover_payments charges --limit 100
python manage.py recover_payments transactions --limit 100
python manage.py recover_payments inbox --limit 100
python manage.py recover_payments consolidations --limit 100
python manage.py process_overdue_installments --limit 100
python manage.py dispatch_payment_events --origin PAYMENTS --limit 100
```

Cada fluxo tem seu próprio cursor UUID opcional `--cursor`. Salvar o cursor retornado
somente após execução concluída; retomar após crash é seguro. Repetição pode revisitar
trabalho, mas não repetir pagamento/alocação. Quando a passagem terminar com cursor
nulo, iniciar uma próxima passagem desde o início para descobrir novos IDs/trabalhos
com backoff vencido. UUID cursor não é watermark temporal de inserção. Não há daemon
ou loop infinito embutido. A plataforma decide frequência e orçamento de carga.

`projections` consome AgreementCreated com receipt durável; não inventa pagamentos.
`charges` consulta a referência estável antes de eventual create com a mesma chave.
`transactions` consulta fatos pela conta/configuração original e alimenta a inbox.
`inbox` processa evidência já persistida. `dispatch_payment_events` separa preparação,
publicação e finalização; por padrão o destino externo é indisponível. A publicação
real exigirá consumidor deduplicado pelo ID original. Não usar on_commit como fila.

`consolidations` reavalia PaymentConsolidationWork usando alocações persistidas.
Incluir essa passagem no agendamento operacional, além da inbox e dos vencimentos.
Pagamento exato e encerramento de evento relevante persistem a intenção no mesmo
commit. O worker revalida evidências e cria SettlementHold junto da transição,
auditoria e outbox. Reexecução é idempotente, sem exigir novo pagamento.
Pendência, divergência ou regra indisponível mantêm o trabalho PENDING, com motivo
e próxima avaliação em 60 segundos; não consomem orçamento de emissão/consulta.
Cada comando continua limitado por página/cursor, sem loop infinito ou rede.
Tenant suspenso adia a avaliação. Falha de banco/auditoria reverte a tentativa e
mantém o trabalho persistido para a passagem seguinte. Não editar status por SQL.
A migration 0016 também enfileira acordos antigos não terminais com todas as
obrigações alocadas; ela não altera estado financeiro nem autoriza quitação sozinha.

## Cobrança CREATING/UNKNOWN e timeout

1. Identificar tenant/charge/configuração/conta, idade e tentativas, sem divulgar chaves.
2. Conservar a reserva impeditiva e a chave externa original. Não emitir nova chave.
3. Confirmar disponibilidade da integração homologada de consulta e seu contrato de
   ausência autoritativa/idempotência. A composição atual não oferece esse serviço.
4. Executar uma página recuperável quando next_attempt_at e lease permitirem. Crash
   antes do envio, resposta perdida e rollback de finalização usam o mesmo fluxo.
5. Após oito tentativas, conservar o estado e abrir investigação operacional. Não
   zerar tentativas, liberar blocking ou forçar FAILED/CANCELLED manualmente.

Lease de 60 segundos vencido não significa ausência de efeito externo. Uma tentativa
antiga pode terminar após a recuperação; o UUID de tentativa impede sobrescrita.
Se o gateway criou a cobrança e o acordo tornou-se inelegível, conservar referência,
falha INELIGIBLE_AFTER_EFFECT e código oculto; cancelamento/compensação requerem
contrato e autoridade aprovados, ainda não implementados.

## Esgotamento da consulta financeira

`transactions` tem orçamento próprio em PaymentQueryRecovery: oito tentativas por
geração, lease de 60 s, token de fencing e backoff próprios. `charges` não consome
esse orçamento. Consulte geração/tentativas/failure_code e a referência original.
Mesmo com emissão esgotada, a descoberta financeira pode consultar pagamentos.

Após investigação e autorização operacional registrada, um operador com acesso
restrito ao runtime pode executar, substituindo os identificadores sintéticos:

```sh
python manage.py resume_payment_query TENANT_UUID CHARGE_UUID \
  --expected-generation 1 \
  --authorization-reference ticket:INC-123 \
  --operator-reference operator:123
python manage.py recover_payments transactions --limit 100
```

Não é endpoint público nem concessão de permissão financeira ao consumidor/staff.
O controle de acesso é a permissão restrita de execução no runtime; referências
externas de autorização devem ser conferidas pelo processo operacional, pois o
comando não consulta um sistema de tickets. Usar IDs técnicos sem PII/segredos.
A retomada exige orçamento esgotado, geração atual e ausência de lease ativo. Grava
registro imutável, auditoria e outbox no mesmo commit. Um erro de auditoria desfaz
inteiramente a retomada. Repetição com geração antiga é recusada; novos workers
usam outro token. Não muda cobranças, chaves, alocações, projeções ou fatos.
Não há reset automático, retomada de emissão esgotada ou liberação de blocking.
A investigação de emissão conserva a mesma referência, e a consulta independente
permite descobrir pagamentos sem repetir uma emissão incerta.

## Inbox, conflitos e dinheiro divergente

| Situação | Procedimento seguro |
| --- | --- |
| Callback antes da resposta de criação | Correlacionar referência estável. Se impossível, conservar inbox/fato/PENDING e consultar depois; não reconhecer quitação por valor/nome. |
| UNKNOWN_CHARGE | Verificar referência/conta e atraso de criação. Recuperar cobrança/consulta e depois inbox conforme backoff. BLOCKED preserva evidência após oito tentativas. |
| Mesmo ID de evento com conteúdo diferente | Preservar original e incidente WebhookIdentityConflict. Investigar provedor/conta/rotação; não sobrescrever payload nem aceitar novo conteúdo como replay. |
| Mesmo pagamento em dois eventos | Verificar identidade financeira; um fato e uma alocação, decisões históricas distintas quando aplicável. Não apagar o evento repetido. |
| Dois pagamentos distintos | Preservar ambos e divergência DUPLICATE_FINANCIAL_PAYMENT; não realocar ou devolver automaticamente. |
| Parcial | Preservar valor real e PARTIAL_PAYMENT, manter obrigação não quitada e emissão automática bloqueada. Não calcular cobrança residual. |
| Excedente | Preservar valor integral e OVERPAYMENT, sem descarte, apropriação, redistribuição ou estorno automático. |
| Conta/moeda/identidade incompatível | Conservar evidência/fato aplicável, impedir alocação e investigar configuração/origem. Não corrigir identificadores por edição de linhas. |
| Confirmação após expiração/cancelamento | Reconhecer fato confiável, conferir alocação/acordo e divergências. Não descartar por ordem de chegada nem reabrir terminal. |
| Estorno | Conservar pagamento/alocação originais e evidência PaymentReversed/REVERSED_PAYMENT. Resolver por futura operação autorizada, sem reconstituição automática de dívida/acordo. |
| Tenant suspenso | Conservar recebimento/fato autenticado; não executar operação comercial proibida. Investigar divergência e autoridade de resolução. |

Não existe nesta entrega endpoint de resolver divergência, reembolso, compensação ou
cancelamento financeiro. A ausência desses contratos deve permanecer bloqueada e
documentada; não ser substituída por SQL administrativo ou por identidade staff fictícia.

## Falhas de auditoria, banco e outbox

Falha de auditoria na reserva impede commit e envio. Falha após efeito externo pode
deixar cobrança no gateway: recuperar referência, nunca repetir com outra chave.
Falha de conciliação reverte fato/alocação/projeções/eventos daquela fase, preservando
a inbox anteriormente recebida. O worker registra tentativas de processamento que
falharam numa transação separada, sem marcar DONE. Banco indisponível pode impedir
até essa contabilização; conservar reserva e repetir após recuperação/backoff.

Monitorar backlog e maior idade por status, UNKNOWN/CREATING, BLOCKED/FAILED, tentativas
esgotadas, conflitos, divergências e falhas de persistência. As métricas de lote JSON
reportam seleção/resultado/cursores; não constituem serviço de alertas pronto.
Indisponibilidade de Redis bloqueia quotas/API, mas não apaga inbox ou fatos.
Readiness deve indicar 503 sem PostgreSQL ou Redis e voltar a 200 após recuperação.
Liveness não depende dessas integrações. Workers não usam Redis como fonte financeira.

OutboxDelivery PENDING com lease vencido pode ser retomada. SENT não regride e FAILED
após oito tentativas exige investigação. Timeout após aceitação no destino pode
gerar redelivery do mesmo envelope; conferir receipt/deduplicação no consumidor.
Não gerar outro ID, editar envelopes ou marcar SENT manualmente.

## Vencimentos e pós-quitação

Sem vínculo imutável de tolerância vigente/aprovada, o scheduler reporta
tolerance_policy_unavailable. Não criar carência zero ou aplicar a regra corrente
retroativamente para liberar o lote. Regras devem estabelecer autoridade, versão,
escopo/vigência e limite inclusivo/exclusivo. Usar BUSINESS_TIME_ZONE central.
Cobrança ambígua/impeditiva, inbox pendente ou divergência exigem reconciliação antes
do atraso. PAID nunca pode voltar a OVERDUE. Pagamento tardio deve regularizar a
obrigação, preservando atraso restante do acordo.

SettlementHold é handoff de quitação ao futuro contrato de reconciliação contábil
da dívida. Conferir acordo, evidência de alocação e versão do saldo original.
Não baixar saldo, liberar nova negociação ou remover hold só porque Agreement está
SETTLED. Liberação requer evidência autorizada de reconciliação do saldo, cujo
contrato ainda é pendente. Comprovantes/consentimento/cronograma permanecem intactos.

## Credenciais, rollback e retenção

Rotação real depende do contrato oficial do provedor: provisionar segredo novo no
ambiente, validar escopo, publicar nova versão de configuração por fluxo autorizado
e manter acesso histórico necessário às cobranças antigas. Não copiar segredos para
JSON/DB/logs. Não trocar conta ou configuração de cobranças emitidas. A composição
atual não oferece CLI de provisionamento de recebedor ou credenciais.

Aplicar todas as migrations antes de servir. Após existirem dados financeiros,
preferir correção para frente e backups; não reverter tabelas ou remover constraints
para liberar operações. Reversões que descartariam evidência são recusadas. Não
apagar fatos, decisões, inbox, outbox, receipts ou evidências para reduzir backlog.
Não há purge, prazo jurídico inventado, WORM ou proteção contra administrador capaz
de desabilitar triggers. Retenção e descarte exigem decisão aprovada, incluindo backups.
