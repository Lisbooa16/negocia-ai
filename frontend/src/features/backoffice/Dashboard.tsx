import { dateTime, dateOnly } from "../../shared/dates";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { z } from "zod";
import {
  BarChart,
  Bar,
  CartesianGrid,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
  LineChart,
  Line,
} from "recharts";
import { useBoundary } from "../../shared/boundary";
import { decimal } from "../../shared/contracts";
import { money } from "../../shared/money";
import { Button, Card, Failure, Loading } from "../../shared/ui";
import type { Membership } from "./Backoffice";
import ScopeSelect from "./ScopeSelect";
export const recoverySchema = z.object({
  as_of: z.string(),
  currency: z.literal("BRL"),
  metrics_version: z.literal(1),
  period: z.object({ from: z.string(), to: z.string(), timezone: z.string() }),
  metrics: z.object({
    agreed_amount: decimal,
    gross_received_amount: decimal,
    gross_allocated_amount: decimal,
    agreements_created: z.number().int(),
    current_settlement_holds: z.number().int(),
    current_overdue_installments: z.number().int(),
    agreements_settled_in_period: z.number().int(),
  }),
  series: z.array(
    z.object({
      date: z.string(),
      agreed: decimal,
      received: decimal,
      allocated: decimal,
    }),
  ),
  current_agreement_states: z.array(
    z.object({ status: z.string(), count: z.number().int() }),
  ),
  divergences: z.array(
    z.object({
      reason: z.string(),
      decisions: z.number().int(),
      affected_transactions: z.number().int(),
    }),
  ),
  received_by_currency: z.array(
    z.object({ currency: z.string(), amount: decimal }),
  ),
  availability: z.record(z.string(), z.string()),
  pending_correlation: z
    .object({
      decisions: z.number().int(),
      affected_transactions: z.number().int(),
    })
    .nullable(),
});
export default function Dashboard({ membership }: { membership: Membership }) {
  const { api, epoch } = useBoundary();
  const [dates, setDates] = useState({
    from: "",
    to: "",
    creditor: "",
    portfolio: "",
  });
  const [filter, setFilter] = useState(dates);
  const query = useQuery({
    queryKey: [epoch, "recovery", filter],
    queryFn: ({ signal }) =>
      api.request(
        `/api/v1/tenants/${membership.tenant_id}/dashboard/recovery/?date_from=${filter.from}&date_to=${filter.to}${filter.creditor ? `&creditor_id=${filter.creditor}` : ""}${filter.portfolio ? `&portfolio_id=${filter.portfolio}` : ""}`,
        recoverySchema,
        { signal },
      ),
    enabled: !!filter.from && !!filter.to,
  });
  return (
    <>
      <h1>Recuperação financeira</h1>
      <p className="muted">
        Valores distintos. Fontes rastreáveis. Uma visão responsável da
        operação.
      </p>
      <ScopeSelect
        tenantId={membership.tenant_id}
        resource="creditors"
        value={dates.creditor}
        onChange={(creditor) => setDates({ ...dates, creditor, portfolio: "" })}
      />
      <ScopeSelect
        key={dates.creditor}
        tenantId={membership.tenant_id}
        resource="portfolios"
        value={dates.portfolio}
        onChange={(portfolio) => setDates({ ...dates, portfolio })}
      />
      <form
        onSubmit={(event) => {
          event.preventDefault();
          setFilter(dates);
        }}
      >
        <div className="actions">
          <label>
            De
            <input
              required
              type="date"
              value={dates.from}
              onChange={(event) =>
                setDates({ ...dates, from: event.target.value })
              }
            />
          </label>
          <label>
            Até
            <input
              required
              type="date"
              value={dates.to}
              onChange={(event) =>
                setDates({ ...dates, to: event.target.value })
              }
            />
          </label>
          <Button disabled={query.isFetching}>Aplicar período</Button>
        </div>
      </form>
      {!filter.from ? (
        <Card>
          <h2>Selecione o período</h2>
          <p>Consulte até 366 dias no fuso comercial da plataforma.</p>
        </Card>
      ) : query.isPending ? (
        <Loading />
      ) : query.isError ? (
        <Failure error={query.error} retry={() => void query.refetch()} />
      ) : (
        <>
          <p>
            Atualizado em{" "}
            {dateTime(query.data.as_of, query.data.period.timezone)} ·{" "}
            {query.data.period.timezone} · métricas v
            {query.data.metrics_version}
          </p>
          <div className="grid">
            {[
              [
                "Valor acordado",
                query.data.metrics.agreed_amount,
                "Formalização no período",
              ],
              [
                "Recebido bruto",
                query.data.metrics.gross_received_amount,
                "Confirmação financeira no período",
              ],
              [
                "Conciliado bruto",
                query.data.metrics.gross_allocated_amount,
                "Criação da alocação no período",
              ],
            ].map(([title, value, description]) => (
              <Card key={title}>
                <h2>{title}</h2>
                <p className="amount">{money(value)}</p>
                <p className="muted">{description}</p>
              </Card>
            ))}
          </div>
          <Card>
            <h2>Acordos formalizados</h2>
            <p className="amount">{query.data.metrics.agreements_created}</p>
            <p>
              {query.data.metrics.agreements_settled_in_period} acordos com
              evento de quitação no período. Quitação não significa baixa
              contábil da dívida.
            </p>
          </Card>
          <Card>
            <h2>Evolução financeira</h2>
            <FinancialTrend series={query.data.series} />
            <p>
              Formalização, confirmação e alocação são atividades de datas
              distintas. Não subtraia esses fluxos para estimar pendência.
            </p>
            <div className="table-wrap">
              <table>
                <caption>Valores exatos por dia comercial (BRL)</caption>
                <thead>
                  <tr>
                    <th>Data</th>
                    <th>Acordado</th>
                    <th>Recebido bruto</th>
                    <th>Conciliado bruto</th>
                  </tr>
                </thead>
                <tbody>
                  {query.data.series.map((item) => (
                    <tr key={dateOnly(item.date)}>
                      <td>{dateOnly(item.date)}</td>
                      <td>{money(item.agreed)}</td>
                      <td>{money(item.received)}</td>
                      <td>{money(item.allocated)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {!query.data.series.length && (
              <p>Nenhuma atividade financeira neste período.</p>
            )}
          </Card>
          <Card>
            <h2>Estado atual dos acordos</h2>
            <p>
              {query.data.metrics.current_settlement_holds} acordos aguardam
              reconciliação do saldo original. Esse indicador não adiciona valor
              recuperado.
            </p>
            <p>
              {query.data.metrics.current_overdue_installments} obrigações estão
              vencidas no estado operacional atual.
            </p>
            <p>
              Snapshot atual de todos os acordos do escopo; não representa
              eventos no período.
            </p>
            <div className="chart">
              <ResponsiveContainer width="100%" height={240}>
                <BarChart data={query.data.current_agreement_states}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="status" />
                  <YAxis allowDecimals={false} />
                  <Tooltip />
                  <Bar dataKey="count" name="Acordos" fill="#2563eb" />
                </BarChart>
              </ResponsiveContainer>
            </div>
            <ul>
              {query.data.current_agreement_states.map((item) => (
                <li key={item.status}>
                  {item.status}: {item.count}
                </li>
              ))}
            </ul>
          </Card>
          <Card>
            <h2>Divergências</h2>
            <p>
              {query.data.pending_correlation
                ? `${query.data.pending_correlation.affected_transactions} transações tiveram decisão de correlação pendente no período (${query.data.pending_correlation.decisions} decisões). Decisões posteriores podem ter resolvido a pendência.`
                : "Fatos sem correlação não são atribuíveis ao credor ou carteira selecionados. Consulte o total autorizado da organização."}
            </p>
            <p>
              Contagens de decisões e de transações afetadas por categoria. As
              categorias podem se sobrepor.
            </p>
            <ul>
              {query.data.divergences.map((item) => (
                <li key={item.reason}>
                  {item.reason}: {item.decisions} decisões ·{" "}
                  {item.affected_transactions} transações
                </li>
              ))}
            </ul>
            {!query.data.divergences.length && (
              <p>Nenhuma decisão divergente no período.</p>
            )}
          </Card>
          <Card>
            <h2>Limites dos indicadores</h2>
            <p>
              Recuperação líquida: indisponível, pois o valor monetário das
              reversões não possui evidência autoritativa.
            </p>
            <p>
              Taxas de conversão e recuperação: indisponíveis até aprovação das
              coortes e denominadores.
            </p>
            <p>Recebimentos de moedas diferentes são mantidos separados:</p>
            <ul>
              {query.data.received_by_currency.map((item) => (
                <li key={item.currency}>{money(item.amount, item.currency)}</li>
              ))}
            </ul>
          </Card>
        </>
      )}
    </>
  );
}

function FinancialTrend({
  series,
}: {
  series: z.infer<typeof recoverySchema>["series"];
}) {
  // Coordinates only. Tooltips/table retain server strings; no financial calculation uses these values.
  function coordinate(value: string) {
    if (!/^\d+\.\d{2}$/.test(value)) return null;
    const cents = BigInt(value.replace(".", ""));
    return cents <= 1000000000000n ? Number(cents) / 100 : null;
  }
  const points = series.map((row) => ({
    ...row,
    agreedPlot: coordinate(row.agreed),
    receivedPlot: coordinate(row.received),
    allocatedPlot: coordinate(row.allocated),
  }));
  if (!points.length) return null;
  if (
    points.some(
      (row) =>
        row.agreedPlot === null ||
        row.receivedPlot === null ||
        row.allocatedPlot === null,
    )
  )
    return (
      <p>
        Valores além da escala visual segura. Consulte a tabela de valores
        exatos.
      </p>
    );
  return (
    <div
      className="chart"
      aria-label="Evolução financeira, valores exatos na tabela"
    >
      <ResponsiveContainer width="100%" height={260}>
        <LineChart data={points}>
          <CartesianGrid strokeDasharray="3 3" />
          <XAxis dataKey="date" />
          <YAxis />
          <Tooltip
            content={({ active, payload }) => {
              const row = recoverySchema.shape.series.element.safeParse(
                payload?.[0]?.payload,
              );
              return active && row.success ? (
                <div className="card">
                  <p>{row.data.date}</p>
                  <p>Acordado: {money(row.data.agreed)}</p>
                  <p>Recebido bruto: {money(row.data.received)}</p>
                  <p>Conciliado bruto: {money(row.data.allocated)}</p>
                </div>
              ) : null;
            }}
          />
          <Line
            dataKey="agreedPlot"
            name="Acordado"
            stroke="#2563eb"
            isAnimationActive={false}
          />
          <Line
            dataKey="receivedPlot"
            name="Recebido bruto"
            stroke="#15803d"
            isAnimationActive={false}
          />
          <Line
            dataKey="allocatedPlot"
            name="Conciliado bruto"
            stroke="#b45309"
            isAnimationActive={false}
          />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
