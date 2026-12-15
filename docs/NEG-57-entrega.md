# NEG-57 — Recuperação financeira (release 1.1)

`GET /api/v1/tenants/{tenant_id}/dashboard/recovery/`, MANAGER com capability
`dashboard:read`. Parâmetros estritos: date_from/date_to, creditor_id e portfolio_id.
Período máximo 366 dias, série diária. Filtros e contagens aplicam tenant antes de
agregar. Filtros estrangeiros não ampliam acesso nem revelam existência.

Read model SQL em `modules/reporting`, snapshot REPEATABLE READ, limite de 5s por
statement, quota Redis 30 relatórios/ator/tenant/minuto e auditoria obrigatória.
Falhas não retornam zeros. Catálogo de definições: [métricas v1](NEG-57-metricas-v1.md).

Cards separam acordado, recebido bruto e conciliado bruto. Séries têm datas de
formalização, confirmação e alocação próprias. Gráficos Recharts incluem tabela
exata e alternativa textual para estados. Coordenadas financeiras possuem limite
de representação; nenhuma conversão numérica alimenta uma regra comercial.

Contagens de divergências distinguem decisões de transações afetadas por categoria.
Snapshot atual de acordos, SettlementHold e parcelas vencidas não é rotulado como
evento histórico. Reversões preservam fatos originais. Líquido, taxa de recuperação
e conversão aparecem indisponíveis por falta de evidência/coorte aprovada.

Testes PostgreSQL cobrem duplicação de webhook, dois fatos de mesmo valor, alocação
única, moeda separada, coortes temporais distintas, tenant estrangeiro, OPERATOR
negado, zero real, filtros vazios e validação de período/ano bissexto. Nenhum teste
de mock de resultado substitui a prova das agregações no PostgreSQL.

O endpoint não faz exports e não altera fatos financeiros. Benchmark local e
limites de volume, quando medidos, estão no relatório consolidado; dataset pequeno
e teste funcional não estabelecem capacidade de produção ou SLA.
