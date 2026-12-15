import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { z } from "zod";
import { policySchema, versionSchema } from "./contracts";
import { useBoundary } from "../../shared/boundary";
import { Button, Card, Failure } from "../../shared/ui";
import type { Membership } from "./Backoffice";
const schema = versionSchema.pick({
  terms: true,
  criteria: true,
  priority: true,
  effective_from: true,
  effective_until: true,
});
const labels = {
  discount_min_pct: "Desconto mínimo (%)",
  discount_initial_pct: "Desconto inicial (%)",
  discount_max_pct: "Desconto máximo (%)",
  max_installments: "Máximo de parcelas",
  min_installment_amount: "Parcela mínima (R$)",
  min_down_payment_pct: "Entrada mínima (%)",
  first_payment_max_days: "Primeiro pagamento: máximo de dias",
  offer_expiry_hours: "Validade (horas)",
  currency: "Moeda",
};
export default function VersionEditor({
  membership,
  policy,
  onSuccess,
}: {
  membership: Membership;
  policy: z.infer<typeof policySchema>;
  onSuccess: () => void;
}) {
  const { api } = useBoundary();
  const form = useForm<z.infer<typeof schema>>({
    resolver: zodResolver(schema),
    defaultValues: schema.parse(policy.latest_version),
  });
  const mutation = useMutation({
    mutationFn: (body: z.infer<typeof schema>) =>
      api.request(
        `/api/v1/tenants/${membership.tenant_id}/policies/${policy.id}/versions/`,
        versionSchema,
        {
          method: "POST",
          body: {
            ...body,
            expected_latest_version: policy.latest_version.version,
          },
        },
      ),
    onSuccess,
  });
  return (
    <Card>
      <h2>Nova versão a partir da versão {policy.latest_version.version}</h2>
      <form onSubmit={form.handleSubmit((body) => mutation.mutate(body))}>
        {Object.entries(labels).map(([key, label]) => {
          const field = key as keyof typeof labels;
          const numeric = [
            "max_installments",
            "first_payment_max_days",
            "offer_expiry_hours",
          ].includes(field);
          return (
            <label key={field}>
              {label}
              <input
                required
                readOnly={field === "currency"}
                {...form.register(
                  `terms.${field}`,
                  numeric ? { valueAsNumber: true } : {},
                )}
              />
            </label>
          );
        })}
        <label>
          Prioridade
          <input
            type="number"
            required
            {...form.register("priority", { valueAsNumber: true })}
          />
        </label>
        <label>
          Início de vigência (ISO com timezone, opcional)
          <input
            {...form.register("effective_from", {
              setValueAs: (value) => value || null,
            })}
          />
        </label>
        <label>
          Fim de vigência (ISO com timezone, opcional)
          <input
            {...form.register("effective_until", {
              setValueAs: (value) => value || null,
            })}
          />
        </label>
        <p>
          Os critérios de seleção da versão de origem serão preservados. O
          servidor valida conflitos de vigência e regras comerciais.
        </p>
        <Button disabled={mutation.isPending}>
          Registrar nova versão em rascunho
        </Button>
        {mutation.isError && <Failure error={mutation.error} />}
      </form>
    </Card>
  );
}
