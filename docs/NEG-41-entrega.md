# NEG-41 — Contraproposta por orçamento

Busca determinística de menor desconto nominal, menor n e menor entrada viável.
Orçamentos Decimal BRL separados, sem renda/CPF/texto livre. Limites contratuais
reais são 0..99,99%, não 0..100%: 10.000 pontos inclusivos, até 23 quantidades
parceladas (2..24). Nenhum percentual válido é descartado. Budget não aparece em
repr, auditoria, evento ou snapshot financeiro.

Filtro inteiro usa lower=max(L,T−nB,0), upper=min(E,T−nM,T−1); só constrói e valida
o plano vencedor com o Pricing Engine existente. Total pagável de cada desconto
vem de DiscountCalculator e Money.to_payable; mínimo usa helper financeiro
compartilhado e CEILING contratual. Não há ORM/rede dentro da busca. Nenhuma
alteração na política para forçar viabilidade. O desconto pode ser menor que inicial.

Nova revisão COUNTER supersede ponteiro corrente atomicamente, preserva histórico,
incrementa versão da sessão. Replay devolve original com validade atual. Tentativa
inviável preserva oferta anterior e registra evento/auditoria. Handoff é somente
evento idempotente, sem mensagem ou atendimento real.

Idempotência de orçamento usa HMAC-SHA256 versionado e chave independente, sem
fallback para SECRET_KEY. O comando imutável guarda somente digest e versão;
registros legados continuam verificáveis com a chave legada. Não persiste orçamento
bruto. Configuração, rotação em duas fases e retenção estão no
[complemento da PR #25](NEG-6-revisao-PR25.md).

API POST offers/counter/ exige versão da sessão e UUID da revisão esperada,
Idempotency-Key, strings monetárias limitadas/sem expoente, CSRF/quota/no-store.
POST handoff/ recebe versão e chave. Migrations negotiation 0007/audit 0019 ampliam
catálogos, preservando constraints existentes.

Validação unitária: sete novos testes aprovados em 11,84 s. Exemplo obrigatório
R$5000/12/R$200/entrada zero → desconto52%, 12×200. Benchmark Windows observado:
8,420702 s, 5201 descontos, 57211 pares. Referência exaustiva pequena comprova
precedência, além de orçamento inválido. Limite algorítmico ≤10000×24; não é SLA.
Mypy: 385 arquivos sem erros. Testes transacionais/replay/handoff em execução.

Correção PR #25: a busca usa resolução imutável capturada sob locks e executa em
autocommit. Nova transação reautentica e revalida saldo/política/calendário, sessão,
revisão e chave antes de persistir ou devolver replay concorrente. Mudança rejeita
comando sem efeito financeiro parcial; cliente reconsulta e decide novo comando.
O as_of original e seu TTL são preservados. Não há retry de cálculo silencioso.
Medições e validações atuais constam no [complemento](NEG-6-revisao-PR25.md).
Acesso público e gate real de acordos continuam bloqueados.
