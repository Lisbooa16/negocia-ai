# NEG-57 — Catálogo de métricas v1

Unidade monetária: strings decimais; BRL salvo agrupamento explícito por moeda.
Escopo: tenant autorizado, com filtros opcionais creditor_id/portfolio_id aplicados
antes de agregar. Período: dias comerciais inclusivos em BUSINESS_TIME_ZONE,
convertidos para [início 00:00, dia seguinte ao fim 00:00) em UTC. Máximo 366 dias.
Série diária. Não há conversão de câmbio, exportação ou cálculo financeiro no JS.

| Identificador | Fonte e população | Timestamp | Fórmula e exclusões |
| --- | --- | --- | --- |
| agreed_amount | Agreement do escopo formalizado no período | created_at | SUM(payable_total), uma linha por acordo. Inclui a coorte histórica mesmo que o estado atual tenha mudado. Não soma parcelas. |
| agreements_created | Mesma coorte | created_at | COUNT de Agreement, sem join de filhos. |
| gross_received_amount | PaymentTransaction confirmado, BRL | confirmed_at | SUM(amount_cents)/100 com Decimal. Unicidade financeira persistida; nenhum webhook/cobrança conta como fato. |
| received_by_currency | PaymentTransaction do período | confirmed_at | Soma independente por currency, sem misturar moedas. |
| gross_allocated_amount | PaymentAllocation única de acordos do escopo | created_at da alocação | SUM(amount_cents)/100. Atividade de conciliação, não fluxo de caixa líquido. |
| agreements_settled_in_period | AgreementEvent SETTLED de acordos do escopo | occurred_at | COUNT DISTINCT agreement_id. Não infere quitação de projeções PAID. |
| current_agreement_states | Todos os acordos do escopo | snapshot as_of | COUNT por estado atual, independente da coorte de criação do filtro. |
| current_settlement_holds | SettlementHold de acordos do escopo | snapshot as_of | COUNT, sem somar dinheiro e sem comando de liberação. |
| current_overdue_installments | InstallmentPaymentState OVERDUE | snapshot as_of | COUNT, sem recalcular vencimento pelo relógio do navegador. |
| divergences.decisions | PaymentReconciliation DIVERGENT | created_at | COUNT de decisões por reason. Não é quantidade de pagamentos. |
| divergences.affected_transactions | Mesmas decisões | created_at | COUNT DISTINCT transaction_id por categoria; categorias podem se sobrepor. Não somar categorias como total de fatos únicos. |
| pending_correlation | Decisões PENDING/UNKNOWN_CHARGE do tenant | created_at | Contagens de decisões e transações distintas; sem atribuição a creditor/portfolio. Com esses filtros retorna null e motivo explícito, nunca zero inventado. |

`series` agrupa os três fluxos monetários por dia comercial, mantendo a semântica
temporal de cada fonte. Totais não se deduplicam por valor; dois pagamentos de
mesmo valor continuam sendo dois fatos. Relacionamentos são filtros/subqueries,
nunca joins de vários filhos sobre os quais se somam valores de Agreement.

Exemplo: acordo de R$ 100,00 formalizado em novembro; pagamento confirmado em
novembro; alocação em dezembro. Dezembro registra acordado 0,00, recebido 0,00 e
conciliado 100,00. A diferença entre esses fluxos não é pendência financeira.
Teste reproduzível: `test_received_and_allocated_use_different_temporal_cohorts`.

Exemplo de deduplicação: dois eventos da mesma transação de R$ 100,00 contam
100,00 recebido. Outra transação distinta de R$ 100,00 mantém recebido 200,00,
mesmo que sua alocação esteja bloqueada por duplicidade financeira. Uma transação
USD é agrupada em USD, não adicionada ao total BRL. Teste:
`test_equal_distinct_payments_and_currencies_are_not_collapsed`.

Sem creditor/portfolio, fatos não correlacionados do tenant pertencem ao universo
recebido. Com esses filtros, somente referências de cobranças atribuíveis aos
acordos filtrados são incluídas. O total filtrado pode ser inferior ao total do
tenant; isso não significa perda ou reconciliação automática.

Reversões aparecem na categoria REVERSED_PAYMENT, preservando o fato original.
Valor revertido/líquido é indisponível porque falta evidência monetária autoritativa.
Taxas de conversão e recuperação são indisponíveis: coortes/denominadores ainda
não foram aprovados. Indisponibilidade é uma string explícita em availability,
não zero. Valor recebido não alocado e saldo residual não são calculados.

Todas as consultas e auditoria usam um snapshot REPEATABLE READ. `as_of` é o
timestamp da transação PostgreSQL. Não há cache compartilhado de relatórios.
Valores para coordenadas do gráfico são limitados a 10^12 centavos e jamais
retornam para regras financeiras; tooltips e tabelas usam strings originais.
Fora dessa escala, apenas a tabela exata é exibida.
