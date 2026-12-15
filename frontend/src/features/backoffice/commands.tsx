import { useRef, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { useBoundary } from "../../shared/boundary";
import { decimal, page } from "../../shared/contracts";
import { Button, Card, Failure, Loading } from "../../shared/ui";
import { Confirm } from "../../shared/Confirm";
import type { Membership } from "./Backoffice";
import { policySchema, portfolioSchema, versionSchema } from "./contracts";
import VersionEditor from "./VersionEditor";
const creditorSchema = z.object({ id: z.uuid(), legal_name: z.string() });
function useCreditors(membership: Membership) {
  const { api, epoch } = useBoundary();
  const [offset, setOffset] = useState(0);
  const query = useQuery({
    queryKey: [epoch, "creditors", offset],
    queryFn: ({ signal }) =>
      api.request(
        `/api/v1/tenants/${membership.tenant_id}/creditors/?limit=20&offset=${offset}`,
        page(creditorSchema),
        { signal },
      ),
  });
  return { ...query, offset, setOffset };
}
const portfolioInput = z.object({
  creditor_id: z.uuid(),
  external_reference: z.string().regex(/^[a-z0-9][a-z0-9._-]{0,99}$/),
  name: z.string().min(1).max(255),
});
export function PortfolioForm({
  membership,
  onSuccess,
}: {
  membership: Membership;
  onSuccess: () => void;
}) {
  const { api } = useBoundary();
  const creditors = useCreditors(membership);
  const form = useForm<z.infer<typeof portfolioInput>>({
    resolver: zodResolver(portfolioInput),
  });
  const mutation = useMutation({
    mutationFn: (body: z.infer<typeof portfolioInput>) =>
      api.request(
        `/api/v1/tenants/${membership.tenant_id}/portfolios/`,
        portfolioSchema,
        { method: "POST", body },
      ),
    onSuccess,
  });
  return (
    <Card>
      <h2>Nova carteira</h2>
      <form onSubmit={form.handleSubmit((body) => mutation.mutate(body))}>
        <label>
          Credor
          <select required {...form.register("creditor_id")}>
            <option value="">Selecione</option>
            {creditors.data?.results.map((item) => (
              <option key={item.id} value={item.id}>
                {item.legal_name}
              </option>
            ))}
          </select>
        </label>
        {creditors.data && (
          <div className="actions">
            <Button
              type="button"
              variant="secondary"
              disabled={!creditors.offset}
              onClick={() => creditors.setOffset(creditors.offset - 20)}
            >
              Credores anteriores
            </Button>
            <Button
              type="button"
              variant="secondary"
              disabled={creditors.offset + 20 >= creditors.data.count}
              onClick={() => creditors.setOffset(creditors.offset + 20)}
            >
              Mais credores
            </Button>
          </div>
        )}
        {creditors.isError && <Failure error={creditors.error} />}
        <label>
          Referência
          <input required {...form.register("external_reference")} />
        </label>
        <label>
          Nome
          <input required {...form.register("name")} />
        </label>
        <Button disabled={mutation.isPending}>Criar carteira</Button>
        {mutation.isError && <Failure error={mutation.error} />}
      </form>
    </Card>
  );
}
const batch = z.object({
  id: z.uuid(),
  status: z.string(),
  total_rows: z.number(),
  debts_created: z.number(),
  debts_skipped: z.number(),
});
export function ImportForm({
  membership,
  portfolioId,
}: {
  membership: Membership;
  portfolioId: string;
}) {
  const { api, epoch } = useBoundary();
  const input = useRef<HTMLInputElement>(null);
  const [key, setKey] = useState(() => crypto.randomUUID());
  const [batchId, setBatchId] = useState("");
  const mutation = useMutation({
    mutationFn: async () => {
      const file = input.current?.files?.[0];
      if (!file || file.size > 2097152)
        throw new Error("Arquivo CSV obrigatório, até 2 MiB.");
      const body = new FormData();
      body.append("file", file);
      return api.request(
        `/api/v1/tenants/${membership.tenant_id}/portfolios/${portfolioId}/imports/`,
        z.object({ replayed: z.boolean(), batch }),
        { method: "POST", body, key, timeoutMs: 120000 },
      );
    },
    onSuccess: (result) => setBatchId(result.batch.id),
  });
  const status = useQuery({
    queryKey: [epoch, "import", portfolioId, batchId],
    queryFn: ({ signal }) =>
      api.request(
        `/api/v1/tenants/${membership.tenant_id}/portfolios/${portfolioId}/imports/${batchId}/`,
        batch,
        { signal },
      ),
    enabled: !!batchId,
  });
  return (
    <>
      <h2>Importação CSV v1</h2>
      <p>
        UTF-8, separado por vírgulas. Até 2 MiB e 1.000 registros. Cabeçalho:
        cpf,full_name,contract_reference,debt_reference,original_amount,outstanding_amount,due_date.
      </p>
      <label>
        Arquivo CSV
        <input
          ref={input}
          type="file"
          accept=".csv,text/csv"
          disabled={mutation.isPending || !!batchId}
          onChange={() => {
            setKey(crypto.randomUUID());
            mutation.reset();
          }}
        />
      </label>
      <Confirm
        title="Importar arquivo"
        pending={mutation.isPending || !!batchId}
        onConfirm={() => mutation.mutate()}
      />
      {mutation.isError && (
        <>
          <Failure error={mutation.error} />
          <p>
            Em caso de resposta perdida, mantenha o mesmo arquivo e repita com a
            mesma intenção.
          </p>
        </>
      )}
      {status.isPending && batchId && <Loading />}
      {status.isError && <Failure error={status.error} />}
      {status.data && (
        <p role="status">
          {status.data.status} · {status.data.total_rows} linhas ·{" "}
          {status.data.debts_created} dívidas criadas ·{" "}
          {status.data.debts_skipped} preservadas.
        </p>
      )}
    </>
  );
}
const policyInput = z.object({
  creditor_id: z.uuid(),
  external_reference: z.string().min(1),
  name: z.string().min(1),
  priority: z.number().int().min(0).max(1000),
  terms: versionSchema.shape.terms,
  criteria: versionSchema.shape.criteria,
});
const termLabels: Record<keyof z.infer<typeof versionSchema>["terms"], string> =
  {
    discount_min_pct: "Desconto mínimo (%)",
    discount_initial_pct: "Desconto inicial (%)",
    discount_max_pct: "Desconto máximo (%)",
    max_installments: "Máximo de parcelas",
    min_installment_amount: "Parcela mínima (R$)",
    min_down_payment_pct: "Entrada mínima (%)",
    first_payment_max_days: "Prazo máximo do primeiro pagamento (dias)",
    offer_expiry_hours: "Validade da oferta (horas)",
    currency: "Moeda",
  };
export function PolicyCreate({
  membership,
  onSuccess,
}: {
  membership: Membership;
  onSuccess: () => void;
}) {
  const { api } = useBoundary();
  const creditors = useCreditors(membership);
  const form = useForm<z.infer<typeof policyInput>>({
    resolver: zodResolver(policyInput),
    defaultValues: { terms: { currency: "BRL" }, criteria: {} },
  });
  const mutation = useMutation({
    mutationFn: (body: z.infer<typeof policyInput>) =>
      api.request(
        `/api/v1/tenants/${membership.tenant_id}/policies/`,
        policySchema,
        { method: "POST", body },
      ),
    onSuccess,
  });
  return (
    <Card>
      <h2>Criar rascunho de política</h2>
      <form onSubmit={form.handleSubmit((body) => mutation.mutate(body))}>
        <label>
          Credor
          <select required {...form.register("creditor_id")}>
            <option value="">Selecione</option>
            {creditors.data?.results.map((item) => (
              <option key={item.id} value={item.id}>
                {item.legal_name}
              </option>
            ))}
          </select>
        </label>
        <p>Política para todas as carteiras deste credor.</p>
        <label>
          Referência
          <input required {...form.register("external_reference")} />
        </label>
        <label>
          Nome
          <input required {...form.register("name")} />
        </label>
        <label>
          Prioridade
          <input
            type="number"
            required
            {...form.register("priority", { valueAsNumber: true })}
          />
        </label>
        {Object.entries(termLabels).map(([key, label]) => {
          const field = key as keyof typeof termLabels;
          const numeric = [
            "max_installments",
            "first_payment_max_days",
            "offer_expiry_hours",
          ].includes(field);
          return (
            <label key={field}>
              {label}
              <input
                readOnly={field === "currency"}
                required
                {...form.register(
                  `terms.${field}`,
                  numeric ? { valueAsNumber: true } : {},
                )}
              />
            </label>
          );
        })}
        <p role="alert">
          {Object.keys(form.formState.errors).length > 0
            ? "Revise os campos obrigatórios. Valores decimais devem usar ponto."
            : ""}
        </p>
        <Button disabled={mutation.isPending}>Criar rascunho</Button>
        {mutation.isError && <Failure error={mutation.error} />}
      </form>
    </Card>
  );
}
export function PolicyVersions({
  membership,
  policy,
  onSuccess,
}: {
  membership: Membership;
  policy: z.infer<typeof policySchema>;
  onSuccess: () => void;
}) {
  const { api, epoch } = useBoundary();
  const [editing, setEditing] = useState(false);
  const [offset, setOffset] = useState(0);
  const versions = useQuery({
    queryKey: [epoch, "versions", policy.id, offset],
    queryFn: ({ signal }) =>
      api.request(
        `/api/v1/tenants/${membership.tenant_id}/policies/${policy.id}/versions/?offset=${offset}&limit=20`,
        page(versionSchema),
        { signal },
      ),
  });
  const publish = useMutation({
    mutationFn: (id: string) =>
      api.request(
        `/api/v1/tenants/${membership.tenant_id}/policies/${policy.id}/versions/${id}/publish/`,
        z.object({ replayed: z.boolean(), version: versionSchema }),
        { method: "POST" },
      ),
    onSuccess: () => {
      void versions.refetch();
      onSuccess();
    },
  });
  return (
    <>
      <p>Versões publicadas são imutáveis. Uma alteração exige nova versão.</p>
      {membership.permissions.includes("policy:version:create") && (
        <Button variant="secondary" onClick={() => setEditing(!editing)}>
          {editing ? "Fechar nova versão" : "Criar nova versão"}
        </Button>
      )}
      {editing && (
        <VersionEditor
          membership={membership}
          policy={policy}
          onSuccess={() => {
            setEditing(false);
            void versions.refetch();
            onSuccess();
          }}
        />
      )}
      {versions.isPending ? (
        <Loading />
      ) : versions.isError ? (
        <Failure error={versions.error} />
      ) : (
        versions.data.results.map((version) => (
          <Card key={version.id}>
            <h2>
              Versão {version.version} · {version.status}
            </h2>
            <dl>
              {Object.entries(termLabels).map(([key, label]) => (
                <div key={key}>
                  <dt>{label}</dt>
                  <dd>
                    {String(version.terms[key as keyof typeof termLabels])}
                  </dd>
                </div>
              ))}
            </dl>
            {version.status === "DRAFT" &&
              membership.permissions.includes("policy:version:publish") && (
                <Confirm
                  title={`Publicar versão ${version.version}`}
                  pending={publish.isPending}
                  onConfirm={() => publish.mutate(version.id)}
                />
              )}
          </Card>
        ))
      )}
      {versions.data && (
        <div className="actions">
          <Button
            variant="secondary"
            disabled={!offset}
            onClick={() => setOffset(offset - 20)}
          >
            Anterior
          </Button>
          <Button
            variant="secondary"
            disabled={offset + 20 >= versions.data.count}
            onClick={() => setOffset(offset + 20)}
          >
            Próxima
          </Button>
        </div>
      )}
      {publish.isError && <Failure error={publish.error} />}
    </>
  );
}
const balanceInput = z.object({
  outstanding_amount: decimal,
  external_update_reference: z.string().regex(/^[a-z0-9][a-z0-9._-]{0,99}$/),
  reason_code: z.string().min(1),
});
export function BalanceForm({
  membership,
  debtId,
  version,
  onSuccess,
}: {
  membership: Membership;
  debtId: string;
  version: number;
  onSuccess: () => void;
}) {
  const { api } = useBoundary();
  const form = useForm<z.infer<typeof balanceInput>>({
    resolver: zodResolver(balanceInput),
  });
  const mutation = useMutation({
    mutationFn: () =>
      api.request(
        `/api/v1/tenants/${membership.tenant_id}/debts/${debtId}/balance-updates/`,
        z.object({
          replayed: z.boolean(),
          snapshot: z.object({ version: z.number() }),
        }),
        {
          method: "POST",
          body: {
            ...form.getValues(),
            expected_version: version,
            status: "OPEN",
            source: "MANUAL",
          },
        },
      ),
    onSuccess,
  });
  return (
    <form onSubmit={(event) => event.preventDefault()}>
      <h2>Atualizar saldo informado</h2>
      <p>
        Versão esperada: {version}. O histórico e os termos dos acordos serão
        preservados.
      </p>
      <label>
        Novo saldo (R$, ponto decimal)
        <input required {...form.register("outstanding_amount")} />
      </label>
      <label>
        Referência única da atualização
        <input required {...form.register("external_update_reference")} />
      </label>
      <label>
        Motivo aprovado
        <select required {...form.register("reason_code")}>
          <option value="">Selecione</option>
          <option value="BALANCE_CORRECTION">Correção</option>
        </select>
      </label>
      <Confirm
        title="Enviar atualização versionada"
        pending={mutation.isPending}
        onConfirm={() => void form.handleSubmit(() => mutation.mutate())()}
      />
      {mutation.isError && <Failure error={mutation.error} />}
    </form>
  );
}
