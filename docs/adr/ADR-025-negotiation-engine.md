# ADR-025 — Motor de negociação transacional

Status: implementado, validação integral pendente. Data: 11/12/2026.

## Decisão

Uma sessão por dívida operacional, identidade estável tenant/customer e TTL
absoluto independente de credencial e oferta. Domínio puro centraliza transições;
aplicação tipada separa ConsumerContext de TenantContext; adapters reautenticam
em cada leitura, escrita e replay sob o protocolo Tenant-first.

Sessão/projeção mutável é distinta de decisão, oferta, comando e evento imutáveis.
FKs compostas PostgreSQL impedem referências cruzadas; checks/uniques e triggers
protegem invariantes locais. Consistência entre tabelas usa transação e leitura
validada; SQL privilegiado pode desabilitar controles. Não há RLS ou garantia contra
administrador de banco malicioso. Constraints são validadas, RESTRICT, não diferíveis.

Lock global: Tenant → Consumer(Customer, Verification, Grant, ConsumerSession) ou
Staff(User, Membership) → Debt/snapshot → política/versões → NegotiationSession →
decisões/revisões/opções/eventos/comandos → Audit. Não se misturam os ramos de
identidade. Tenant serializa escritores compatíveis, inclusive publicação e saldo;
IDs equivalentes em ordem determinística. Nenhuma rede sob locks de negócio.
COUNTER usa duas transações independentes nessa ordem: captura de resolução
imutável e revalidação/commit, com cálculo puro entre elas. Requer autocommit no
chamador; rejeita transação externa com counter_requires_autocommit (503) para não
manter locks acidentalmente por savepoints. A segunda transação repete autorização,
elegibilidade e idempotência antes de comparar a resolução integral, exceto as_of.
Mudança de saldo, política ou data comercial rejeita com version_conflict (409);
expiração/revogação falha fechada. O snapshot mantém as_of da captura; TTL não é
renovado pelo tempo gasto calculando. Evento, projeção, revisão, comando e auditoria
persistem atomicamente. Writers de saldo/publicação/acordo devem manter Tenant-first.
O lookup de acordos continua local; adaptador futuro não deve fazer rede sob locks.

PolicyResolver e núcleo SQL de candidatos são compartilhados; fronteiras de
autorização e auditoria permanecem distintas. Gate ActiveAgreementLookup local
NONE/ACTIVE/UNAVAILABLE falha fechado em produção. Fonte real é NEG-46; ausência
de módulo não prova ausência de acordo interno ou externo.

Precisão segue ADR-022/024. Sem float ou arredondamento intermediário: Money e
DiscountCalculator preservam exatos; PaymentCalculator converte contrato a centavos,
conservando ajuste pagável−exato. Snapshot fechado v1 reconstrói somente tipos
allowlist e campos conhecidos e passa PricingValidator antes de exposição. Colunas
numéricas canônicas são comparadas ao snapshot. JSON não contém orçamento bruto.

Busca COUNTER percorre pontos-base inclusivos dos contratos reais (0..99,99%),
menor desconto, menor n, menor entrada; usa filtro inteiro e os serviços financeiros
consolidados para produzir o vencedor. Não usa dados sensíveis ou IA.

Idempotência persistente escopa tenant/customer/debt/operação/chave e intenção
tipada incluindo sessão/versões. Orçamentos são protegidos por HMAC independente;
não se armazena valor bruto. Chaves são versionadas em mapa configurado, com uma
versão ativa para gravação; cada comando guarda sua versão. null identifica o
algoritmo/chave legados sem reescrever o histórico append-only. Replay usa somente
a chave identificada pelo registro, com comparação constante do digest. Chave
histórica ausente falha 503; não se interpreta como comando novo. Conservar chaves
por todo o tempo de retenção dos comandos e backups restauráveis. Nesta entrega,
sem purge autorizado, essa retenção é indefinida. O procedimento operacional está
no [complemento da PR #25](../NEG-6-revisao-PR25.md).
Replay reautentica e reporta validade atual, sem reativar oferta ou renovar TTL.
Eventos comerciais e auditoria obrigatória são atômicos; seq não usa sequência SQL
global e reverte com rollback. Auditoria de leitura não duplica evento comercial.

GET não materializa expiração. Refresh explícito gera nova INITIAL pelos termos
atuais; nova COUNTER exige orçamento novamente. CheckOfferUsability não aceita,
reserva ou registra consentimento. NEG-45/46 repetirão suas precondições.

## Acesso e fronteiras

Consumidor vê sessão/histórico próprio enquanto dívida segue visível no NEG-25,
inclusive sessão CLOSED/EXPIRED. Não se amplia acesso a dívida oculta. Manager e
Operator têm somente negotiation:history:read explícito; superuser sem vínculo é
negado. Não há staff abrindo sessão em nome do consumidor. Canais WHATSAPP/VOICE
continuam reservados; PORTAL é imposto pela fronteira autenticada atual.

Eventos não carregam PII, credenciais/digests, orçamento, dinheiro, texto livre ou
termos privados. Retenção/privacidade precisam de revisão antes do piloto; não se
alega conformidade LGPD integral. Nenhum aceite, acordo, pagamento ou atendimento
externo. NEG-47/54/55/58/59/60 são integrações futuras.

## Verificação

Relatórios NEG-38..44 documentam comandos, resultados reais e pendências.
Nenhuma implementação é declarada pronta para produção pública por passar testes.

Atualização em 13/12/2026: validade efetiva única para geração, consulta, check e
refresh inclui a validação integral de snapshots do Pricing Engine. As correções
não ampliam gates públicos, estados reservados ou capacidades de acordos.
