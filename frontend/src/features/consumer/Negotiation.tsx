import { dateOnly, dateTime } from "../../shared/dates";
import { useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useBoundary } from "../../shared/boundary";
import {
  agreement,
  agreementSummary,
  page,
  offer,
  presentation,
  session,
} from "../../shared/contracts";
import { Button, Card, Failure, Loading } from "../../shared/ui";
import { money } from "../../shared/money";
import { ApiError } from "../../shared/api";
const budgetSchema = z.object({
  monthly_budget: z
    .string()
    .regex(
      /^(?:0|[1-9]\d{0,15})(?:\.\d{1,2})?$/,
      "Use um valor decimal, por exemplo 150.00.",
    ),
  down_payment_budget: z
    .string()
    .regex(/^(?:0|[1-9]\d{0,15})(?:\.\d{1,2})?$/, "Use um valor decimal."),
});
export default function Negotiation() {
  const { sessionId } = useParams();
  const { api, epoch } = useBoundary();
  const cache = useQueryClient();
  const [selected, setSelected] = useState<string | null>(null);
  const intent = useRef<{ payload: string; key: string } | null>(null);
  const form = useForm<z.infer<typeof budgetSchema>>({
    resolver: zodResolver(budgetSchema),
    defaultValues: { monthly_budget: "", down_payment_budget: "0.00" },
  });
  const state = useQuery({
    queryKey: [epoch, "negotiation", sessionId],
    queryFn: ({ signal }) =>
      api.request(`/api/v1/consumer/negotiations/${sessionId}/`, session, {
        signal,
      }),
  });
  const existing = useQuery({
    queryKey: [epoch, "agreement-for-session", sessionId],
    queryFn: ({ signal }) =>
      api.request(
        `/api/v1/consumer/agreements/?session_id=${sessionId}`,
        page(agreementSummary),
        { signal },
      ),
    enabled: state.isSuccess,
  });
  const offers = useQuery({
    queryKey: [epoch, "offer", sessionId],
    queryFn: ({ signal }) =>
      api.request(
        `/api/v1/consumer/negotiations/${sessionId}/offers/current/`,
        offer,
        { signal },
      ),
    enabled: state.isSuccess,
  });
  const mutation = useMutation({
    mutationFn: async (kind: "initial" | "counter" | "refresh") => {
      setSelected(null);
      const body = {
        expected_session_version:
          offers.data?.session_version ?? state.data?.version,
        ...(kind !== "initial"
          ? { expected_offer_revision: offers.data?.id }
          : {}),
        ...(kind === "counter" ? form.getValues() : {}),
      };
      const payload = JSON.stringify({ kind, body });
      const key =
        intent.current?.payload === payload
          ? intent.current.key
          : crypto.randomUUID();
      intent.current = { payload, key };
      return api.request(
        `/api/v1/consumer/negotiations/${sessionId}/offers/${kind}/`,
        offer,
        { method: "POST", body, key },
      );
    },
    onSuccess: async () => {
      intent.current = null;
      await cache.invalidateQueries({ queryKey: [epoch, "offer", sessionId] });
      await cache.invalidateQueries({
        queryKey: [epoch, "negotiation", sessionId],
      });
    },
  });
  if (state.isPending) return <Loading />;
  if (state.isError) return <Failure error={state.error} />;
  if (existing.data?.results[0])
    return (
      <Card>
        <h1>Acordo formalizado</h1>
        <Link
          className="button"
          to={`/consumer/agreements/${existing.data.results[0].id}`}
        >
          Acompanhar acordo existente
        </Link>
      </Card>
    );
  return (
    <>
      <Link to="/consumer">← Suas dívidas</Link>
      <h1>Uma proposta para recomeçar</h1>
      <p>Situação: {state.data.status}</p>
      {offers.isPending ? (
        <Loading />
      ) : offers.isError ? (
        offers.error instanceof ApiError && offers.error.status === 404 ? (
          <Card>
            <h2>Consulte suas primeiras propostas</h2>
            <p>O credor verificará elegibilidade e condições atuais.</p>
            <Button
              disabled={mutation.isPending || state.data.expired}
              onClick={() => mutation.mutate("initial")}
            >
              Consultar propostas
            </Button>
          </Card>
        ) : (
          <Failure error={offers.error} retry={() => void offers.refetch()} />
        )
      ) : (
        <>
          <p>
            Validade informada:{" "}
            {offers.data.expires_at ?? "Nenhuma proposta vigente"}
          </p>
          {offers.data.reason && (
            <p role="status">Disponibilidade: {offers.data.reason}</p>
          )}
          <div className="grid">
            {offers.data.options?.map((option) => (
              <Card key={option.id}>
                <h2>{option.mode === "CASH" ? "À vista" : "Parcelado"}</h2>
                <p className="amount">{money(option.payable_total)}</p>
                <p>
                  Desconto: {option.discount_pct}% · Entrada:{" "}
                  {money(option.down_payment)}
                </p>
                <p>
                  Valor exato: {money(option.exact_total)}
                  <br />
                  Ajuste contratual: {money(option.rounding_adjustment)}
                </p>
                <Schedule payments={option.payments} />
                <Button
                  disabled={
                    mutation.isPending || offers.data.status !== "CURRENT"
                  }
                  onClick={() => setSelected(option.id)}
                >
                  Revisar termos
                </Button>
              </Card>
            ))}
          </div>
          <Button
            variant="secondary"
            disabled={mutation.isPending || state.data.expired}
            onClick={() =>
              mutation.mutate(offers.data.id ? "refresh" : "initial")
            }
          >
            Consultar propostas atuais
          </Button>
          {offers.data.id && (
            <Card>
              <h2>Qual é o seu orçamento?</h2>
              <form
                onSubmit={form.handleSubmit(() => mutation.mutate("counter"))}
              >
                <label>
                  Orçamento mensal (R$, use ponto decimal)
                  <input
                    inputMode="decimal"
                    {...form.register("monthly_budget")}
                    aria-invalid={!!form.formState.errors.monthly_budget}
                  />
                </label>
                <p role="alert">
                  {form.formState.errors.monthly_budget?.message}
                </p>
                <label>
                  Orçamento para entrada (R$)
                  <input
                    inputMode="decimal"
                    {...form.register("down_payment_budget")}
                  />
                </label>
                <p role="alert">
                  {form.formState.errors.down_payment_budget?.message}
                </p>
                <Button disabled={mutation.isPending}>
                  Consultar novas propostas
                </Button>
              </form>
            </Card>
          )}
          {selected && offers.data.id && (
            <Review
              key={`${offers.data.id}:${selected}:${offers.data.session_version}`}
              sessionId={state.data.id}
              revisionId={offers.data.id}
              optionId={selected}
              onClose={() => setSelected(null)}
            />
          )}
        </>
      )}
      {mutation.isError && <Failure error={mutation.error} />}
    </>
  );
}
export function Schedule({
  payments,
}: {
  payments: {
    kind: string;
    index: number | null;
    amount: string;
    due_date: string;
  }[];
}) {
  return (
    <div className="table-wrap">
      <table>
        <caption>Cronograma contratual</caption>
        <thead>
          <tr>
            <th>Obrigação</th>
            <th>Vencimento</th>
            <th>Valor</th>
          </tr>
        </thead>
        <tbody>
          {payments.map((payment, index) => (
            <tr key={index}>
              <td>
                {payment.kind === "DOWN_PAYMENT"
                  ? "Entrada"
                  : payment.kind === "CASH"
                    ? "À vista"
                    : `Parcela ${payment.index}`}
              </td>
              <td>{dateOnly(payment.due_date)}</td>
              <td>{money(payment.amount)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
function Review({
  sessionId,
  revisionId,
  optionId,
  onClose,
}: {
  sessionId: string;
  revisionId: string;
  optionId: string;
  onClose: () => void;
}) {
  const { api, epoch } = useBoundary();
  const cache = useQueryClient();
  const navigate = useNavigate();
  const [consent, setConsent] = useState("");
  const keys = useRef(new Map<string, string>());
  const query = useQuery({
    queryKey: [epoch, "terms", sessionId, revisionId, optionId],
    queryFn: ({ signal }) =>
      api.request(
        `/api/v1/consumer/negotiations/${sessionId}/offers/${revisionId}/options/${optionId}/terms/`,
        presentation,
        { signal },
      ),
  });
  const accept = useMutation({
    mutationFn: () => {
      if (!query.data || consent !== query.data.terms_hash)
        throw new Error("Consent required");
      const t = query.data.terms;
      const key =
        keys.current.get(query.data.terms_hash) ?? crypto.randomUUID();
      keys.current.set(query.data.terms_hash, key);
      return api.request(
        `/api/v1/consumer/negotiations/${sessionId}/accept/`,
        agreement,
        {
          method: "POST",
          key,
          body: {
            expected_session_version: t.session_version,
            offer_revision_id: t.revision_id,
            offer_option_id: t.option_id,
            terms_schema_version: t.schema_version,
            terms_hash: query.data.terms_hash,
            accepted: true,
          },
        },
      );
    },
    onSuccess: (result) => navigate(`/consumer/agreements/${result.id}`),
    onError: () => {
      setConsent("");
      void query.refetch();
      void cache.invalidateQueries({ queryKey: [epoch, "offer", sessionId] });
      void cache.invalidateQueries({
        queryKey: [epoch, "agreement-for-session", sessionId],
      });
    },
  });
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} />;
  const t = query.data.terms;
  return (
    <Card>
      <h2>Revise seu acordo</h2>
      <p>
        {t.creditor_name} · {t.debt_reference}
      </p>
      <p>
        Total pagável: <strong>{money(t.payable_total)}</strong>
      </p>
      <p>
        Valor original: {money(t.original_amount)} · Entrada:{" "}
        {money(t.down_payment)}
      </p>
      <Schedule payments={t.payments} />
      <p>{t.consent_text}</p>
      <p>Validade: {dateTime(t.expires_at)}</p>
      <label className="consent">
        <input
          type="checkbox"
          checked={consent === query.data.terms_hash}
          disabled={accept.isPending || query.isFetching}
          onChange={(event) =>
            setConsent(event.target.checked ? query.data.terms_hash : "")
          }
        />
        Li e concordo com os termos desta proposta.
      </label>
      <div className="actions">
        <Button
          disabled={
            consent !== query.data.terms_hash ||
            accept.isPending ||
            query.isFetching
          }
          onClick={() => accept.mutate()}
        >
          Confirmar acordo
        </Button>
        <Button
          variant="secondary"
          disabled={accept.isPending}
          onClick={onClose}
        >
          Voltar
        </Button>
      </div>
      {accept.isError && (
        <>
          <Failure error={accept.error} />
          <p>
            O resultado pode ter sido registrado. Consulte novamente antes de
            confirmar outra intenção. A mesma chave será preservada nesta tela.
          </p>
        </>
      )}
    </Card>
  );
}
