# NEG-8 — Payment Management

Implementação e validação: 14/12/2026; conclusão documental: 15/12/2026.
Branch: `feature/NEG-8-payment-management`.
Base: `2f508f1`, contendo `9d97431` e as correções da PR #26.
Jira NEG-8/50/51/52/53 consultado somente para leitura. Sem push, PR, consulta de CI,
merge, mudança de status ou sprint. Documentação por card: [50](NEG-50-entrega.md),
[51](NEG-51-entrega.md), [52](NEG-52-entrega.md), [53](NEG-53-entrega.md).

Correções posteriores ao review da PR #27: [relatório de correções](NEG-8-PR27-correcoes.md).
Segunda revisão: [consolidação durável e teste intermitente](NEG-8-PR27-segunda-revisao.md).
As métricas abaixo descrevem a entrega original `95323f5`; os resultados da revisão
estão separados nesse relatório.

## Resultado e disponibilidade

O escopo técnico local inclui contratos independentes e tipados, configuração
tenant/credor/conta versionada, cobrança recuperável, idempotência persistente local
e externa, inbox, três níveis de deduplicação, fatos imutáveis, conciliação exata,
divergências, projeção PAID/OVERDUE, integração NEG-48, hold pós-quitação, outbox com
entrega recuperável e comandos de lote. Cronogramas, consentimento e comprovante
originais permanecem imutáveis; nenhum saldo da dívida é alterado.

Não há Pix real homologado. Gateway, consulta financeira, regra de emissão e destino
externo padrão são indisponíveis; o callback de fornecedor retorna 503. NEG-25 segue
fechado. Não há endpoint genérico de confirmar pagamento, estornar, liberar hold,
aprovar carência ou provisionar conta. Pagamento parcial/excedente/duplicado e estorno
não recebem compensação automática. Antecipação, ordem de pagamento, carência,
quebra, cancelamento e baixa dependem de regras/contratos aprovados.

## Arquitetura e segurança

Decisões completas: [ADR-027](adr/ADR-027-recoverable-payment-management.md).
Procedimentos de investigação/recuperação: [runbook](NEG-8-runbook.md).

| Componente | Responsabilidade e garantia |
| --- | --- |
| PaymentGateway / PaymentWebhookVerifier / PaymentTransactionReader | Ports separados; Money.cents exatos, UTC, identidade/conta/configuração, capabilities e erros normalizados. Nenhuma API de fornecedor presumida. |
| FinancialAccount / FinancialConfiguration | Titularidade única provedor/conta por tenant/credor, FK composta, versões imutáveis, referências env de segredos; identidade da emissão preservada após rotação. |
| PaymentCharge / PaymentCommand | Reserva durável CREATING; intenção canônica e chave estável. Índice parcial impeditivo inclusive após expiração/cancelamento, sem substituição sem prova externa aprovada. |
| Recuperação de cobrança | Reserva/aquisição → rede em autocommit → finalização. Lease de 60 s, attempt UUID/fencing, oito tentativas, backoff limitado; trabalhador antigo não sobrescreve confirmação. |
| PaymentWebhookEvent | Inbox mínima persistida antes de aceitação, hash/identidade, UTC/correlation ID, tentativas/retomada. Conflito conserva evidência original e registra incidente. |
| PaymentTransaction | Fato financeiro append-only independente do ID do webhook. FK/trigger conferem origem normalizada; eventos diferentes podem referir o mesmo pagamento. |
| PaymentReconciliation / PaymentAllocation | Decisões históricas PENDING/MATCHED/DIVERGENT; alocação integral única de transação e obrigação. Parcial/excedente/duplicado/estorno preservados sem quitação arbitrária. |
| InstallmentPaymentState | Projeção derivada do cronograma imutável, inicializada em lote sob Tenant-first ou consumindo AgreementCreated idempotentemente. PAID exige alocação válida no commit. |
| PersistedPaymentAuthority / OverdueAuthority | Evidência local verificável, com alocação/evento/regra; transição exclusivamente via DjangoAgreementLifecycle. Default do NEG-48 continua indisponível. |
| SettlementHold | Evidência de quitação e versão de saldo original; gate adicional no início e elegibilidade da negociação, sem reclassificar SETTLED como ativo nem baixar dívida. |
| ApprovedTolerance / DjangoOverdue | Regra vinculada/imutável, vigência e limite explícito; BUSINESS_TIME_ZONE, lote por cursor, revalidação de fatos e ambiguidade, sem multa/juros/quebra. |
| PaymentEvent / PaymentOutbox / OutboxDelivery / OutboxReceipt | Envelope append-only, estado de entrega separado, publicação fora de locks, fencing/backoff/oito tentativas e consumidor local deduplicado. Sem promessa de exactly-once. |

Reutilizados: Money e fronteira contratual do Pricing, autenticação/reautenticação
NEG-25, visibilidade e snapshots financeiros, AgreementLifecycle/TransitionEvidence,
lookup real NEG-7, auditoria obrigatória, correlation ID, CSRF, quotas Redis e
respostas private/no-store. Nenhuma nova dependência/broker/framework foi adicionada.

Locks seguem Tenant-first, ramo consumidor quando aplicável, Debt → NegotiationSession
→ Agreement → obrigações/cobrança → fatos/alocações/projeções → histórico/outbox/audit.
O lock do tenant serializa escritores compatíveis; seleção global de candidatos não
ocorre sob esse lock. Criação/consulta/publicação recusam atomic externo e fazem rede
fora de transações. Secret manager não é chamado sob lock: não há adapter real.

Constraints PostgreSQL protegem contas/tenant/credor, identidade externa, duplicidade,
BRL/valor exato, alocação integral, motivos e estados. Triggers protegem append-only,
identidade e projeções. Checks diferidos no commit ligam PAID/alocação,
fato/auditoria/outbox e DONE/conciliação. SQL privilegiado ainda pode desabilitar
controles; não há RLS/WORM ou declaração de conformidade bancária/LGPD integral.

## API e operação

| Método e rota | Comportamento |
| --- | --- |
| POST consumer/agreements/{agreement}/installments/{installment}/charges/ | Objeto vazio, Idempotency-Key UUID; 201 utilizável, 200 replay, 202 ambíguo; escopo e credencial revalidados. |
| GET consumer/payments/charges/{charge}/ | Leitura histórica autenticada/auditada; código só se valor/conta/estado/elegibilidade/expiração confirmada permitirem. |
| GET consumer/agreements/{agreement}/payment-status/ | Estado operacional separado do comprovante, projeções próprias, sem mutação de termos financeiros. |
| POST payments/webhooks/{provider}/ | Callback indisponível sem integração oficial. 503 por padrão, 413 acima de 64 KiB; sem autenticação de consumidor ou bypass global de CSRF. |

Prefixo `/api/v1/`. Consumidor mantém CSRF, quota Redis, payload estrito e erros
400/403/404/409/413/429/503 sanitizados. UUID não autoriza acesso; tenant/customer/valor/
recebedor não são recebidos como autoridade. OpenAPI gerado documenta as superfícies
DRF do consumidor. O callback indisponível e seus gates estão explicitados neste
contrato; esquema real de autenticação/ACK só poderá ser definido com fornecedor.

Não havia infraestrutura de scheduler/broker apropriada. Os comandos internos
recover_payments, process_overdue_installments e dispatch_payment_events processam
páginas de 1..1000 e retornam cursores/métricas técnicas. O runbook define retomada,
backoff, esgotamento, incidentes e contratos para agendamento externo futuro.

## Testes e evidências locais

As evidências não versionadas estão em `.git/neg8/`; contêm dados exclusivamente
sintéticos. Artefatos principais: baseline.log, baseline-tests.xml,
baseline-coverage.json, baseline-rerun.log/xml, final-suite.log, final-tests.xml,
final-coverage.json, benchmarks-final.log, benchmarks-tests.xml, benchmark-summary.json,
docker-build.log, docker-migrate.log, docker-*.json, openapi.log, mypy.log e precommit.log.

Baseline efetivo: execução integral sobre o código original em worktree isolado,
3.461 aprovados e cinco falhas ao gravar benchmarks porque `.git` do worktree é um
arquivo. Os cinco casos passaram depois sobre o mesmo código original com diretório
de artefatos válido: **3.466 casos aprovados consolidados**, sem falha funcional
remanescente. A primeira execução também avisou timeout ao remover o banco de testes;
o banco dedicado inválido foi removido antes da repetição. Nenhum banco compartilhado
foi usado. Cobertura real: 9.222/9.470 linhas, 1.846/2.004 branches, combinada 96,4616%.

Regressão final: **3.706 testes aprovados em 1.846,192 s (30 min 46 s), zero
falhas, erros ou skips**. São 240 casos a mais que a baseline. Os 12 casos opt-in
adicionais passaram em 102,261 s, também sem falhas, erros ou skips.

| Cobertura | Baseline | Final (suíte completa) | Diferença |
| --- | ---: | ---: | ---: |
| Linhas | 9.222/9.470 — 97,3812% | 10.447/10.716 — 97,4897% | +0,1085 pp |
| Branches | 1.846/2.004 — 92,1158% | 2.077/2.258 — 91,9841% | −0,1317 pp |
| Combinada | 96,4616% | 96,5315% | +0,0700 pp |
| payments linhas / branches / combinada | Não existia | 98,3673% / 91,2000% / 97,1525% | 1.205/1.225 linhas; 228/250 branches |
| agreements linhas / branches / combinada | 100% / 100% / 100% | 100% / 100% / 100% | Preservada |
| negotiation linhas / branches / combinada | 96,5922% / 88,6100% / 94,8007% | 96,5498% / 88,5057% / 94,7391% | 1.735/1.797 linhas; 462/522 branches |

A queda pequena em branches globais é uma limitação real desta entrega, apesar do
aumento de linhas e cobertura combinada; não é descrita como ausência de regressão
em todas as métricas. Foram inspecionados os 22 branches restantes de payments.
Incluem recusas de projeção inconsistente, comando com intenção incompatível,
obrigação ausente/invisível, recuperação de tenant suspenso, autoridade/evidência
inválida, alvo incompatível de transição, configuração de conta incompatível e
fencing na consulta financeira. Parte depende de estados barrados por constraints
ou de chamadas internas inválidas; isso não equivale a execução coberta. Os fluxos
de idempotência, dinheiro divergente, rollback, concorrência, autorização e timeout
têm testes comportamentais próprios descritos abaixo. O domínio de contratos está
integralmente coberto. Não houve remoção
de asserts/testes, novos skips, redução de thresholds ou exclusões de cobertura.
O levantamento de cobertura não inclui migrations, conforme a configuração original;
seus efeitos são exercitados por testes reais e smoke em banco novo.

| Verificação local | Resultado |
| --- | --- |
| uv sync --locked | Dependências resolvidas pelo lock, sem alteração de dependências. |
| Ruff lint / format | Aprovados; 727 arquivos formatados conforme regra. |
| mypy src | Aprovado, 474 arquivos fonte. |
| pre-commit --all-files | Todos os hooks aprovados, incluindo documentação e benchmark. |
| Django check / makemigrations --check --dry-run | Zero problemas e nenhuma migration pendente de geração. |
| spectacular --validate --fail-on-warn | Aprovado. |
| Dockerfile de produção | Build local aprovado, UID 10001; tests/fakes ausentes da imagem. |
| PostgreSQL 17 novo / reaplicação | Todas as migrations, incluindo payments 0014, aplicadas; reaplicação sem pendências. |
| Smoke HTTP | live/ready 200; falha isolada de PostgreSQL e Redis mantém live 200, ready 503; recuperação volta a 200. |
| Composição padrão | UnavailablePaymentGateway e UnavailableChargePolicy confirmados na imagem. |

Evidências locais preservadas em `.git/neg8/`: baseline-tests.xml,
baseline-rerun.xml, baseline-coverage.json, final-tests.xml, final-coverage.json,
summary.json, benchmarks-tests.xml, benchmarks-final.log, benchmark-summary.json,
docker-migrate-final.log e docker-final-*.json. Os dados brutos Linux também estão
em linux-evidence/. São artefatos locais ignorados pelo Git, sem credenciais reais.
O resultado final é o JUnit integral preservado; o container descartável já não
estava presente na retomada de 15/12. Nenhum recurso Docker NEG-8 permanece ativo.

Execuções interrompidas não são tratadas como aprovação. Uma retomada intermediária
com reuse-db encontrou dados residuais; o banco de testes descartável foi recriado
explicitamente e a execução final usa create-db. Hashes de src/tests são preservados
para conferir que o código testado permaneceu estável.

A primeira regressão final no Windows encerrou com exceção nativa de acesso à
memória durante coleta de lixo em `urllib.parse.parse_qsl`, em teste legado de
identidade; ela não conta como aprovação. A repetição integral usa container Linux
local, Python 3.11.1 e as mesmas dependências travadas, PostgreSQL 17 e Redis 7.4.
O runner conferiu SHA-256 de 652 arquivos de src/tests antes de iniciar. A baseline
foi executada no Windows; essa diferença de sistema operacional limita comparação
de duração, mas não altera código, testes, critérios ou exclusões de cobertura.

## Performance local observada

Benchmark opt-in reproduzível: `uv run pytest docs/benchmarks -q -s`, PostgreSQL 17,
Redis 7.4, Python 3.11.1, dados sintéticos e gateway determinístico. O script mede
queries de todas as fases, pipeline completo por pagamento, tempo do primeiro lock
adquirido até commit e latência do fake separadamente. Doze casos passaram: quatro
benchmarks, duas ordens webhook/scheduler, duas ordens quitação/nova negociação,
upgrade/reapply com acordo legado, guard de reversão com pagamento, rollback/retomada
da outbox e fronteira de meia-noite comercial. As corridas
observam espera por lock no PostgreSQL real.

| Caso | Obrigações | Queries totais | Mediana pipeline/pagamento (ms) | Mediana lock→commit (ms) | Máximo lock→commit (ms) | Replay inbox (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| CASH | 1 | 156 | 706,422 | 61,649 | 299,896 | 26,147 |
| 12 parcelas | 12 | 1542 | 539,785 | 66,614 | 247,113 | 15,733 |
| 24 parcelas | 24 | 3054 | 539,242 | 66,073 | 246,852 | 15,999 |
| Entrada 10% + 12 parcelas | 13 | 1668 | 574,088 | 68,215 | 245,909 | 16,310 |

Fake: medianas de 0,05215 a 0,06745 ms, sem rede real e sem pretensão de medir gateway.
As queries incluem reautenticação de reserva/leitura, leases, inbox, auditoria,
outbox e consolidação. A materialização contratual é limitada a 25 linhas; inicializar
projeções usa leitura/bulk_create em lote, não get_or_create por parcela. Histórico
financeiro não é materializado integralmente. O volume total cresce com os pagamentos
processados, como mostram as bases de 12/24 fatos reais sintéticos.

São amostras locais pequenas, executadas com outros trabalhos Docker/testes no host;
o máximo de retenção sofreu essa contenção. Não há comparação controlada de SLA,
garantia de latência, throughput de produção ou capacidade de fornecedor. O tempo
lock→commit inclui Python/SQL/commit, não apenas execução de query. O dispatcher e
o scheduler têm tamanho máximo verificável, mas não foi homologada carga distribuída.

## Recuperação financeira demonstrada

| Cenário | Evidência comportamental |
| --- | --- |
| Timeout após criação externa | test_timeout_recovers_same_external_key: UNKNOWN, reserva impeditiva, uma criação externa e consulta recuperadora com chave original. |
| Crash entre fases / auditoria na finalização | test_crash_after_provider_effect_and_audit_failure_are_recoverable: efeito existe, estado local CREATING e retomada após lease. |
| Mesmo webhook | test_cash_end_to_end_receipt_replay_and_settlement: ID original, DONE sem efeitos repetidos. |
| Dois eventos para uma transação | test_two_events_same_transaction_and_two_distinct_payments e races: um fato/alocação, decisões históricas distintas. |
| Dois pagamentos para uma obrigação | Mesmos testes: dois fatos e no máximo uma alocação; divergência preservada. |
| Parcial / excedente | test_divergence_preserves_money_without_allocation: valor recebido integral e motivo estruturado, sem PAID. |
| Confirmação após expiração/cancelamento | test_late_confirmation_preserved_and_old_events_never_regress: fato/alocação válidos, sem regressão por evento antigo. |
| Falha de auditoria na conciliação | test_audit_failure_rolls_back_processing_but_preserves_inbox: rollback dos efeitos e recebimento ainda PENDING. |
| Recuperação da inbox | test_worker_command_records_failed_inbox_attempt_after_rollback e test_unknown_reference_retains_fact_pending_decision_and_retries. |
| Webhook vs scheduler | test_webhook_scheduler_lock_orders, ambas as ordens; scheduler adia ambiguidade ou encontra PAID/terminal. |
| Pós-quitação | test_gate_blocks_new_negotiation_without_changing_active_lookup: NONE no lookup, hold bloqueia nova sessão, saldo original intacto. |
| Estorno / terminal | test_reversal_preserves_original_fact_and_allocation e test_confirmed_payment_for_terminal_agreement_remains_divergent. |

## Matriz de aceite por card

Status abaixo distingue implementação técnica de disponibilidade operacional.
Evidência de teste refere-se aos arquivos em `tests/integration/payments/`, salvo
unitários e benchmarks explicitados. Todas as superfícies reais dependentes de
fornecedor/regra continuam fechadas, mesmo com contratos implementados.

| Card / critério | Status técnico | Implementação | Teste / evidência | Limitação |
| --- | --- | --- | --- | --- |
| 50: ports tipados, precisão, erros | Implementado | domain/contracts, application/ports | unit/payments/test_contracts | Integração de SDK/HTTP não selecionada. |
| 50: configuração/conta/capabilities | Implementado | FinancialAccount/Configuration + FKs | contratos, SQL, rotação | Provisionamento operacional aprovado pendente. |
| 50: rede fora de locks | Validado localmente | fases autocommit | NetworkBoundaryGateway, query/outbox tests | Timeouts/allowlist reais dependerão do adapter. |
| 50: fake isolado/default indisponível | Implementado | gateways indisponíveis; fake em tests | composição unitária/API gate | Pix real dependente de homologação externa. |
| 51: titularidade/reautenticação/replay | Validado localmente | reserve/get, NEG-25 | boundaries/API/races | Gate NEG-25 permanece fechado. |
| 51: valor contratual/payload estrito | Validado localmente | Money.cents + Installment | contratos/API/receipt | Sem valor/recebedor arbitrário. |
| 51: idempotência/duplicidade SQL | Validado localmente | PaymentCommand/índice impeditivo | flow/integrity/races | Substituição bloqueada sem encerramento aprovado. |
| 51: timeout/crash/worker antigo | Validado localmente | lease, consulta, fencing | recovery/boundaries/failures | Garantia externa depende do fornecedor. |
| 51: código utilizável/expiração | Validado localmente | validade confirmada distinta | confirmed_provider_expiration, API | Nenhum código real disponível. |
| 52: verificação/autenticidade | Contrato implementado | receive_webhook/verifier | verifier original bytes/reject | Callback real e quota específica bloqueados até contrato oficial. |
| 52: inbox durável/ACK/conflitos | Validado localmente | receive + fingerprint/incidente | flow/recovery/integrity | ACK HTTP oficial ainda não definido. |
| 52: fato/identidade financeira | Validado localmente | PaymentTransaction + trigger | SQL/duplicate/races | Identificador real dependerá do fornecedor. |
| 52: alocação/reconciliação exata | Validado localmente | decisões + unique + PAID | flow/integrity/remaining_boundaries | Resolução divergente é futura operação autorizada. |
| 52: parcial/excedente/duplicado/estorno | Implementado e testado | fatos/divergências/evidência | flow/recovery/remaining_boundaries | Sem reembolso, compensação ou saldo residual. |
| 52: fora de ordem/correlação tardia | Validado localmente | referência estável/inbox pendente | recovery/fencing | Pendência pode adiar operações no tenant. |
| 52: AgreementLifecycle/quitacão | Validado localmente | autoridades persistidas | CASH, regularização, benchmarks 12/24/entrada | Ativação sem regra válida permanece bloqueada. |
| 52: gate saldo original | Validado localmente | SettlementHold + gate NEG-6 | gate test + dívida inalterada | Baixa/liberação dependem de contrato financeiro aprovado. |
| 52: outbox/consulta/recuperação | Validado localmente | delivery/receipt/query job | outbox/query/commands | Publicação externa não homologada. |
| 53: regra/data comercial | Contrato implementado | TolerancePolicy/ApprovedTolerance | contratos/boundary/overdue | Nenhuma carência/autoridade inventada. |
| 53: lote/cursor/idempotência | Validado localmente | DjangoOverdue/comando | overdue/outbox commands | Scheduler de plataforma ainda precisa ser configurado. |
| 53: PAID/ambiguidade/terminal | Validado localmente | revalidação Tenant-first | overdue/races | Bloqueio conservador exige reconciliação. |
| 53: regularização/atraso remanescente | Validado localmente | consolidação de todas obrigações | overdue/remaining_boundaries | Sem quebra, multa, juros ou notificação. |
| Todos: migrations/segurança/checks | Validados localmente | migrations/append-only/CSRF/quotas | 3.706 testes + 12 opt-in, SQL, Docker, static checks | Pequena queda de branches; homologação financeira/operacional separada. |

## Commits locais e revisão final

| Commit | Cards | Resultado |
| --- | --- | --- |
| `adad884` | NEG-50 | Contratos de gateway independentes e configuração financeira. |
| `430c2af` | NEG-51/52/53 | Fluxos recuperáveis, persistência, API, comandos e testes. |
| `de03960` | NEG-52/53 | Versão real do agregado nos envelopes da outbox. |
| `19d13e1` | NEG-51/52/53 | Índices e consultas com escopo de tenant. |
| `8394613` | NEG-52/53 | Evidência da regra de tolerância nas transições. |

A revisão reproduziu um envelope de atraso com versão 2 quando o acordo já estava
na versão 4; o teste falhou antes da correção e passou depois. A consolidação usa
agora a versão do acordo em todos os eventos aplicáveis. A revisão também vinculou
a regra imutável às transições ACTIVE/OVERDUE e conferiu índices das consultas
operacionais. A migration 0013 protege o escopo completo do comando; a 0014 inclui
os índices. Nenhum hook foi ignorado. O commit documental final completa esta
sequência; seu identificador está no relatório de conclusão da execução.

## Riscos residuais e contratos futuros

Fornecedor precisa comprovar idempotência/ausência autoritativa, identidade estável,
conta, autenticação de callback, consulta de transações, expiração, retries, timeout,
rotação e allowlist. Não é possível inferir essas garantias dos testes sintéticos.
Regras de emissão, tolerância, ordem/antecipação, estorno, retenção e reconciliação
contábil continuam pendentes. Contas reais exigem provisionamento por integração
aprovada; a entrega não opera custódia, split ou repasse.

NEG-9 pode consumir GETs de cobrança/status e envelopes versionados, mas não deve
expor flags de confirmação/PAID/quitacão nem fabricar identidade. Código Pix somente
quando utilizável; 202 é pendência, não pagamento confirmado. Backoffice futuro
precisa de autoridade e operações específicas para tratar divergência/baixa/liberação
do hold, sem reescrever fatos nem reconstruir termos aceitos.

Serialização por tenant e bloqueio conservador por inbox pendente limitam throughput.
Emissão e consulta financeira possuem orçamentos independentes de oito tentativas;
a consulta esgotada admite retomada operacional auditada. Não há retenção jurídica definida, purge, alertas
externos ou SLA. Logs e métricas evitam PII, mas IDs históricos ainda exigem acesso
restrito e governança de backups. Não há proteção absoluta contra administrador SQL.
