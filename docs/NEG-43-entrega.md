# NEG-43 — Validade e revisões

Ofertas reutilizam OfferRevision/OfferOption, sem modelo paralelo. GET lê snapshot
e deriva CURRENT/EXPIRED/SUPERSEDED/STALE/UNAVAILABLE. Expiração é exclusiva,
sem escrita incidental ou renovação por replay. Mudança de saldo/política, acordo,
sessão ou primeiro vencimento passado impede status utilizável. Indisponibilidade
do gate falha fechada. Identidade/visibilidade são verificadas antes da resposta.

CheckOfferUsability é port interno, sem endpoint de aceite: exige option/revision
da sessão autorizada, ponteiro corrente, versões, clock, gate e política atuais;
hidrata snapshot e PricingValidator. Não reserva, aceita nem registra consentimento.
NEG-45/46 deverão repetir tudo na transação futura.

RefreshOffer é comando explícito e idempotente: versão de sessão e UUID de revisão,
nova INITIAL pelos termos vigentes, sem recuperar orçamento antigo. Nova COUNTER
exige orçamento novamente em offers/counter/. Refresh preserva estado negociando,
incrementa versão e supersede atomicamente. Falha mantém histórico anterior.
Evento OFFER_EXPIRED é materializado somente no comando, uma vez por revisão;
GET anterior não o escreve. Migration 0009/0010 adiciona referência de revisão
no evento e operação REFRESH, com FK composta RESTRICT não diferível.

67 testes de estados/integração aprovados em 26,19 s. Cenário novo prova expiry
exato e +1µs, leitura sem escrita, refresh, replay, revisão original imutável e
check interno de opção supersedida. Mypy 389 arquivos sem erros, Ruff e OpenAPI
validate --fail-on-warn aprovados. Pre-commit no commit.

Baseline Linux imutável confirmado: 2975 testes em 1434,62 s, sem avisos;
cobertura combinada 96,7793% (97% exibido), linhas 97,4606%, branches 93,4697%.
7177/7364 linhas, 1417/1516 branches. Não é resultado da implementação atual.

Pendentes para aceite integral: toda matriz de concorrência, migrações populadas,
round-trips adversos adicionais e gates finais. Risco: Tenant serializa avaliações;
fonte de acordos real e operação pública continuam bloqueadas.

## Correção complementar da PR #25

`status()` usa a avaliação completa de `present()`, incluindo integridade do
snapshot, termos originais, saldo/vencimento e primeira data do calendário.
`initial()` só reutiliza a geração quando essa validade efetiva é CURRENT;
current/check_option/refresh seguem a mesma avaliação. Regressões cobrem os quatro
caminhos com calendário passado e mudanças de saldo, vencimento e termos sem troca
de identificadores. Ver [evidências atuais](NEG-6-revisao-PR25.md).
