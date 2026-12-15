import { dateTime } from "../../shared/dates";
import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { z } from "zod";
import { useBoundary } from "../../shared/boundary";
import { agreement, decimal, receipt } from "../../shared/contracts";
import { money } from "../../shared/money";
import { Button, Card, Failure, Loading } from "../../shared/ui";
import { Schedule } from "./Negotiation";
import { useExpired } from "../../shared/useExpired";
const charge = z.object({
  id: z.uuid(),
  status: z.enum([
    "CREATING",
    "PENDING",
    "UNKNOWN",
    "CONFIRMED",
    "EXPIRED",
    "FAILED",
    "CANCELLED",
  ]),
  amount: decimal,
  currency: z.literal("BRL"),
  expires_at: z.string(),
  pix_copy_paste: z.string(),
  qr_code: z.string(),
});
const paymentStatus = z.object({
  agreement_id: z.uuid(),
  status: z.string(),
  installments: z.array(
    z.object({
      installment_id: z.uuid(),
      status: z.enum(["PENDING", "PAID", "OVERDUE"]),
      version: z.number(),
      paid_at: z.string().nullable(),
    }),
  ),
});
export default function Agreement() {
  const { agreementId } = useParams();
  const { api, epoch } = useBoundary();
  const query = useQuery({
    queryKey: [epoch, "agreement", agreementId],
    queryFn: ({ signal }) =>
      api.request(`/api/v1/consumer/agreements/${agreementId}/`, agreement, {
        signal,
      }),
  });
  const document = useQuery({
    queryKey: [epoch, "receipt", agreementId],
    queryFn: ({ signal }) =>
      api.request(
        `/api/v1/consumer/agreements/${agreementId}/receipt/`,
        receipt,
        { signal },
      ),
  });
  const status = useQuery({
    queryKey: [epoch, "payment-status", agreementId],
    queryFn: ({ signal }) =>
      api.request(
        `/api/v1/consumer/agreements/${agreementId}/payment-status/`,
        paymentStatus,
        { signal },
      ),
  });
  const currentCharges = useQuery({
    queryKey: [epoch, "current-charges", agreementId],
    queryFn: ({ signal }) =>
      api.request(
        `/api/v1/consumer/agreements/${agreementId}/charges/current/`,
        z.array(
          z.object({
            id: z.uuid(),
            installment_id: z.uuid(),
            status: z.string(),
          }),
        ),
        { signal },
      ),
  });
  return (
    <>
      <Link to="/consumer">← Portal</Link>
      <h1>Seu acordo</h1>
      {query.isPending ? (
        <Loading />
      ) : query.isError ? (
        <Failure error={query.error} />
      ) : (
        <Card>
          <h2>Acordo {query.data.id}</h2>
          <p>Situação: {query.data.status}</p>
          <p>A formalização não representa pagamento ou baixa da dívida.</p>
        </Card>
      )}
      {document.isPending ? (
        <Loading />
      ) : document.isError ? (
        <Failure error={document.error} />
      ) : (
        <Card>
          <h2>Comprovante do acordo</h2>
          <p>{document.data.terms.creditor_name}</p>
          <p>Aceito em: {dateTime(document.data.accepted_at)}</p>
          <p>
            Total contratual:{" "}
            <strong>{money(document.data.terms.payable_total)}</strong>
          </p>
          <Schedule payments={document.data.terms.payments} />
          <p>{document.data.terms.consent_text}</p>
          <p className="muted">
            Este documento registra os termos aceitos e não é um recibo de
            pagamento.
          </p>
          <Button variant="secondary" onClick={() => window.print()}>
            Imprimir comprovante
          </Button>
        </Card>
      )}
      <h2>Acompanhamento de pagamentos</h2>
      {status.isPending || currentCharges.isPending ? (
        <Loading />
      ) : status.isError ? (
        <Failure error={status.error} />
      ) : currentCharges.isError ? (
        <Failure error={currentCharges.error} />
      ) : (
        status.data.installments.map((item) => (
          <Card key={item.installment_id}>
            <h2>Obrigação {item.installment_id}</h2>
            <p>
              Situação:{" "}
              {item.status === "PAID"
                ? "Paga"
                : item.status === "OVERDUE"
                  ? "Vencida"
                  : "Pendente"}
            </p>
            {item.paid_at && (
              <p>Pagamento alocado em {dateTime(item.paid_at)}</p>
            )}
            {item.status !== "PAID" && (
              <Charge
                agreementId={status.data.agreement_id}
                installmentId={item.installment_id}
                initialId={
                  currentCharges.data.find(
                    (charge) => charge.installment_id === item.installment_id,
                  )?.id ?? null
                }
              />
            )}
          </Card>
        ))
      )}
    </>
  );
}
function Charge({
  agreementId,
  installmentId,
  initialId,
}: {
  agreementId: string;
  installmentId: string;
  initialId: string | null;
}) {
  const { api, epoch } = useBoundary();
  const [key] = useState(() => crypto.randomUUID());
  const [id, setId] = useState<string | null>(initialId);
  const [copied, setCopied] = useState(false);
  const create = useMutation({
    mutationFn: () =>
      api.request(
        `/api/v1/consumer/agreements/${agreementId}/installments/${installmentId}/charges/`,
        charge,
        { method: "POST", key },
      ),
    onSuccess: (result) => setId(result.id),
  });
  const query = useQuery({
    queryKey: [epoch, "charge", id],
    queryFn: ({ signal }) =>
      api.request(`/api/v1/consumer/payments/charges/${id}/`, charge, {
        signal,
      }),
    enabled: !!id,
    refetchInterval: (query) =>
      query.state.data &&
      ["CREATING", "UNKNOWN", "PENDING"].includes(query.state.data.status) &&
      query.state.dataUpdateCount < 20 &&
      !query.state.error
        ? 15000
        : false,
    refetchIntervalInBackground: false,
  });
  const data = query.data ?? create.data;
  const expired = useExpired(data?.expires_at);
  return (
    <>
      <p className="muted">
        Pix depende de um provedor homologado. Se indisponível, nenhuma cobrança
        fictícia será apresentada.
      </p>
      {!id && (
        <Button disabled={create.isPending} onClick={() => create.mutate()}>
          Consultar cobrança Pix
        </Button>
      )}
      {create.isError && <Failure error={create.error} />}
      {query.isError && <Failure error={query.error} />}
      {data && (
        <>
          <p role="status">
            Cobrança: {data.status} · {money(data.amount)}
          </p>
          {data.status === "UNKNOWN" || data.status === "CREATING" ? (
            <p>
              A situação está sendo verificada. Não efetue outro pagamento nem
              crie uma nova cobrança.
            </p>
          ) : data.status === "PENDING" &&
            !query.isError &&
            !expired &&
            data.pix_copy_paste &&
            Date.parse(data.expires_at) > Date.now() ? (
            <>
              <p>Validade: {dateTime(data.expires_at)}</p>
              <label>
                Código Pix copia e cola
                <textarea readOnly value={data.pix_copy_paste} />
              </label>
              <Button
                onClick={() => {
                  void navigator.clipboard
                    .writeText(data.pix_copy_paste)
                    .then(() => setCopied(true))
                    .catch(() => setCopied(false));
                }}
              >
                Copiar código Pix
              </Button>
              <p role="status">
                {copied
                  ? "Código copiado. A cópia não confirma pagamento."
                  : ""}
              </p>
            </>
          ) : (
            <p>
              O código não está disponível. A confirmação de uma cobrança não
              comprova alocação ou quitação do acordo.
            </p>
          )}
          <Button variant="secondary" onClick={() => void query.refetch()}>
            Atualizar situação
          </Button>
        </>
      )}
    </>
  );
}
