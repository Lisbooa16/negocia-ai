# ADR-026 — Formalização atômica de acordos

Atualização da PR #26: o evento imutável persiste `rule_version`, exigido por
constraint em BREACHED/CANCELLED. A migration 0005 não reescreve decisões antigas
e bloqueia reverse que perderia versões registradas. O lookup usa duas contagens
SQL e índice tenant/debt/status, sem materializar todos os estados em Python;
NULL, estado desconhecido, duplicidade ou indisponibilidade continuam falhando
fechado. Detalhes e limites no [relatório da revisão](../NEG-7-revisao-PR26.md).

Data: 13/12/2026. Implementação local; homologação de negócio e acesso público separados.

## Contexto e decisão

NEG-45/46/47 constituem uma única operação. Não existe persistência de aceite
definitivo isolado. `AcceptOfferCommand` exige confirmação booleana estrita,
UUIDs, versão positiva, schema 1 e SHA-256 hexadecimal. Valores financeiros,
canal e identidade não são recebidos do consumidor. A representação fechada
`AgreementTerms` contém somente campos explicitamente conhecidos, Decimal em
strings, datas ISO, identificadores normalizados, JSON UTF-8 ordenado sem espaços.
O hash inclui a versão da sessão apresentada, o texto do consentimento e todo o
cronograma. Política privada, orçamento, credenciais e evidência bruta não entram
no contrato público, na outbox ou nos logs.

O snapshot do NEG-6 continua sendo a fonte financeira. A validade efetiva de
`DjangoOfferRepository.present` revalida os snapshots pelo PricingValidator e
compara saldo, política, versões e calendário. A formalização não usa o resultado
anterior de `check_option` como autorização. Depois dessa validação, a cópia do
snapshot não executa uma segunda validação do Pricing Engine. O cronograma é
copiado integralmente, sem novo cálculo, quantização ou distribuição de centavos.
Total exato, pagável e ajuste assinado permanecem separados. A entrada positiva
é uma obrigação própria; entrada zero não cria linha. Sequência contratual é
1..N, separada do índice residual de parcelas. BRL e vencimentos são imutáveis.

## Transação, locks e replay

Ordem: Tenant → Customer → Verification → Grant → ConsumerSession → Debt →
resolução de política → NegotiationSession → Agreement → cronograma/histórico/
comandos/outbox → Audit. O store NEG-25 reautentica a credencial persistida dentro
da transação e compara o principal completo. O lock do tenant serializa escritores
compatíveis, incluindo publicação e saldo. Não há rede externa sob esses locks.
O cálculo de contrapropostas continua fora dos locks, em duas transações NEG-6.

Replay consulta o comando após reautenticação e escopo de titularidade, antes de
exigir dívida OPEN, política vigente ou sessão operacional. A intenção SHA-256
inclui todos os campos do comando, exceto a própria chave. O escopo persistente é
tenant/customer/debt/ACCEPT/key; a identidade não depende da credencial temporária.
Intenção divergente conflita. Replay não cria consentimento, obrigação, evento,
outbox nem nova versão; sua auditoria de acesso é obrigatória. Nova chave exige
todas as precondições atuais. Não há reparo automático de inconsistências.

Uma transação persiste acordo PENDING_PAYMENT/v1, consentimento, cronograma,
OFFER_ACCEPTED e AGREEMENT_CREATED na negociação (duas versões e eventos),
histórico inicial, comando, envelope AgreementCreated e auditorias de aceite e
criação. A validade exclusiva e o primeiro vencimento são conferidos novamente
antes de retornar da persistência. Qualquer falha impede o commit integral.

## Integridade física

FKs compostas validadas, RESTRICT e não diferíveis protegem os escopos de sessão,
opção, dívida/contrato, política, saldo e identidade. Unicidade parcial
`agr_one_blocking_debt(tenant_id,debt_id)` cobre PENDING_PAYMENT/ACTIVE/OVERDUE,
inclusive inserções SQL concorrentes. Datas, sequência, moeda, valores finitos,
hash, versão e estados têm checks. O trigger de projeção permite somente estado,
versão e updated_at, com incremento unitário e matriz explícita. Os demais
registros de negócio são append-only por triggers PostgreSQL.

Exceção deliberada ao padrão de verificações imediatas: `agr_complete` é um
constraint trigger DEFERRABLE INITIALLY DEFERRED. A soma do cronograma, o vínculo
circular acordo/consentimento e a completude de várias tabelas só existem ao final
da transação. O trigger verifica o estado final persistido, não a imagem
intermediária NEW: consentimento apontado, fonte financeira, identidade, parcelas
iguais aos termos, soma, sessão formalizada, eventos, comando, auditoria e outbox.
Também rejeita sessão formalizada sem acordo e transição sem histórico/comando/
auditoria. Os filhos continuam com FKs imediatas; a exceção não autoriza referências
cruzadas nem estados parciais observáveis após commit. Testes omitem escritas e
deixam o PostgreSQL rejeitar o commit real, além de testar exceções intermediárias.

Os triggers de negociação anteriores são substituídos de forma aditiva: liberam
somente OFFER_GENERATED/NEGOTIATING → OFFER_ACCEPTED → AGREEMENT_CREATED.
COMPLETED permanece indisponível. Não são removidas as proteções de identidade,
relógio, versão ou histórico.

## Outbox e gate

Não havia transactional outbox. O novo envelope durável contém ID estável, tenant,
aggregate/version, tipo/schema, instante UTC, correlation ID e referências de
acordo/dívida/consentimento. Não contém CPF, OTP, token, orçamento ou termos
financeiros completos. Não há broker, dispatcher ou publicação de rede. NEG-8
deverá implementar entrega fora da transação, com deduplicação do consumidor;
nenhuma garantia de entrega exatamente uma vez é feita.

`DjangoActiveAgreementLookup` substitui a indisponibilidade padrão do NEG-6 por
consulta local PostgreSQL na transação: NONE apenas após ausência confirmada,
ACTIVE para estados impeditivos, UNAVAILABLE fora de transação, diante de estado
inválido, duplicidade ou falha SQL. Um savepoint contém a falha SQL sem transformar
indisponibilidade em ausência. NEG-25 continua bloqueado no startup e nas APIs.

## Ciclo de vida e comprovante

O domínio define a matriz completa dos seis estados. Transições exigem versão,
relógio UTC monotônico e fatos confirmados específicos. Cancelamento/quebra também
exigem referência de regra aprovada. `TransitionAuthority` autentica a origem
técnica e fornece fatos locais confiáveis; o adapter padrão recusa tudo. O serviço
interno persiste projeção, histórico, chave e auditoria atomicamente. Não há endpoint
PATCH de estado nem fonte operacional fictícia de pagamentos. O replay reautoriza
a origem, conserva evento/versão e audita o acesso. A dívida não recebe baixa.

O comprovante JSON v1 usa exclusivamente consentimento e cronograma persistidos;
verifica schema, hash, identidade financeira e parcelas antes da resposta. Estado
operacional aparece em envelope separado. Alterar credor, política, saldo ou estado
não reescreve o documento. Consulta histórica exige a cadeia atual NEG-25 e o mesmo
tenant/customer, sem reutilizar o filtro OPEN. Não há bypass de staff.

## Consequências e limites

Serialização por tenant limita throughput; verificações diferidas têm custo
proporcional ao número de obrigações (até 25). Medições locais não são SLA.
SQL privilegiado pode desabilitar triggers ou editar auditoria: não se promete
WORM, RLS ou proteção absoluta contra administradores. Hash não é assinatura
digital nem declaração de validade jurídica ou conformidade LGPD integral.

Migrations de acordo não devem ser revertidas após haver compromissos reais:
remover tabelas perderia termos, parcelas e evidência. Reverter catálogo de auditoria
também exige ausência dos novos eventos. Testes reverse/reapply usam somente dados
NEG-6 e banco dedicado; rollback operacional deve preservar o schema e os registros.
Carência, quebra, autoridade de cancelamento, valores já pagos, retenção jurídica,
gateway e conciliação continuam pendentes. Não existem defaults comerciais novos.
