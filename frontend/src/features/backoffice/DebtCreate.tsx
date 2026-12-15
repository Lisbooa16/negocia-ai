import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { z } from "zod";
import { debtSchema } from "./contracts";
import { useBoundary } from "../../shared/boundary";
import { Button, Card, Failure } from "../../shared/ui";
import ScopeSelect from "./ScopeSelect";
import type { Membership } from "./Backoffice";
const amount = z.string().regex(/^(?:0|[1-9]\d{0,15})\.\d{2}$/);
const schema = z.object({
  contract_id: z.uuid(),
  portfolio_id: z.uuid(),
  external_reference: z.string().regex(/^[a-z0-9][a-z0-9._-]{0,99}$/),
  original_amount: amount,
  outstanding_amount: amount,
  currency: z.literal("BRL"),
  due_date: z.iso.date(),
});
export default function DebtCreate({
  membership,
  onSuccess,
}: {
  membership: Membership;
  onSuccess: () => void;
}) {
  const { api } = useBoundary();
  const form = useForm<z.infer<typeof schema>>({
    resolver: zodResolver(schema),
    defaultValues: { currency: "BRL", contract_id: "", portfolio_id: "" },
  });
  const mutation = useMutation({
    mutationFn: (body: z.infer<typeof schema>) =>
      api.request(
        `/api/v1/tenants/${membership.tenant_id}/debts/`,
        debtSchema,
        { method: "POST", body },
      ),
    onSuccess,
  });
  return (
    <Card>
      <h2>Cadastrar dívida</h2>
      <p>
        Selecione um contrato e uma carteira autorizados. A compatibilidade será
        validada pelo servidor.
      </p>
      <ScopeSelect
        tenantId={membership.tenant_id}
        resource="contracts"
        value={form.watch("contract_id")}
        onChange={(value) => form.setValue("contract_id", value)}
      />
      <ScopeSelect
        tenantId={membership.tenant_id}
        resource="portfolios"
        value={form.watch("portfolio_id")}
        onChange={(value) => form.setValue("portfolio_id", value)}
      />
      <form onSubmit={form.handleSubmit((body) => mutation.mutate(body))}>
        <label>
          Referência da dívida
          <input required {...form.register("external_reference")} />
        </label>
        <label>
          Valor original (R$, ponto decimal)
          <input
            required
            inputMode="decimal"
            {...form.register("original_amount")}
          />
        </label>
        <label>
          Saldo informado (R$, ponto decimal)
          <input
            required
            inputMode="decimal"
            {...form.register("outstanding_amount")}
          />
        </label>
        <label>
          Vencimento
          <input type="date" required {...form.register("due_date")} />
        </label>
        <p role="alert">
          {Object.keys(form.formState.errors).length
            ? "Revise os campos e selecione contrato e carteira."
            : ""}
        </p>
        <Button disabled={mutation.isPending}>Cadastrar dívida</Button>
        {mutation.isError && <Failure error={mutation.error} />}
      </form>
    </Card>
  );
}
