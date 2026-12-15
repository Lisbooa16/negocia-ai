# NEG-54 — Portal autenticado de dívidas (release 1.0)

Shell responsivo pt-BR, consulta real da sessão, listagem paginada, detalhe e
logout em `frontend/src/features/consumer/Consumer.tsx`. As dívidas continuam
limitadas pelo Debt Reader NEG-25 a tenant/customer e à cadeia operacional ativa.
O portal não aceita tenant/customer como prova de identidade nem persiste CPF.

`GET /api/v1/consumer/auth/session/` é a única ampliação de sessão: reautenticação
persistida, quota, auditoria obrigatória e no-store; retorna authenticated e UUID
opaco de fronteira de cache, sem cookie/token/PII em JSON. Guards aguardam a
resposta. Cookies dedicados de staff e consumer não são intercambiáveis.

Identificação, desafio, reenvio e verificação públicos estão **bloqueados por
dependência de identidade/delivery homologados**, conforme ADR-015. Não foi criado
um formulário que simule receber um OTP inexistente. Rotas públicas consumer
apresentam indisponibilidade e instrução neutra; a autoridade sintética é usada
exclusivamente na composição de teste e faz o exchange real do grant.

As telas distinguem loading, lista vazia, acesso expirado, falha transitória,
429 e indisponibilidade. Nenhum saldo/credor aparece antes da sessão validada.
Não há redirects externos ou parâmetro returnTo; navegação usa rotas internas.
Elegibilidade comercial é avaliada pelo comando de negociação no backend; não se
deduz elegibilidade de saldo ou data no navegador.

Evidências: testes RTL de sessão pendente/expirada/indisponível/vazia/autenticada;
Playwright público em desktop/320px e jornada autenticada com PostgreSQL/Redis.
Regressão NEG-25 permanece responsável pela matriz detalhada de enumeração,
revogação, suspensão, quotas e isolamento A1/A2/B1. Ver relatório consolidado para
resultados e limitações; não confundir gate público com falha de implementação.
