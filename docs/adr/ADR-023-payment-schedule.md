# ADR-023 — Vencimentos mensais ancorados

Status: aceito. NEG-36.

Datas são date estrito. A referência comercial vem exclusivamente do snapshot
NEG-32, conferido em America/Sao_Paulo; instantes técnicos permanecem UTC.
O primeiro pagamento respeita evaluate_first_payment_days inclusivo.
Cada mês é calculado desde a primeira data, preservando seu dia original e
limitando ao último dia disponível. Fevereiro nunca muda a âncora de março.
Entrada positiva ocupa a primeira data e desloca a primeira parcela um mês;
entrada zero não gera item. CASH tem um pagamento único.

NO_ADJUSTMENT: dias corridos, sem deslocamentos de sábado/domingo/feriados.
Calendário útil configurável exigirá evolução explícita e versionada dos termos.
Não há I/O, relógio, expiração de oferta ou calendário parcial em overflow.
