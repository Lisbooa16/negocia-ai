import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { z } from "zod";
import { portfolioSchema } from "./contracts";
import { useBoundary } from "../../shared/boundary";
import { Failure } from "../../shared/ui";
import { Confirm } from "../../shared/Confirm";
import type { Membership } from "./Backoffice";
const schema = z.object({
  name: z.string().min(1).max(255),
  status: z.enum(["ACTIVE", "INACTIVE"]),
});
export default function PortfolioEditor({
  membership,
  portfolio,
  onSuccess,
}: {
  membership: Membership;
  portfolio: z.infer<typeof portfolioSchema>;
  onSuccess: () => void;
}) {
  const { api } = useBoundary();
  const form = useForm<z.infer<typeof schema>>({
    resolver: zodResolver(schema),
    defaultValues: {
      name: portfolio.name,
      status: portfolio.status === "ACTIVE" ? "ACTIVE" : "INACTIVE",
    },
  });
  const mutation = useMutation({
    mutationFn: (body: z.infer<typeof schema>) =>
      api.request(
        `/api/v1/tenants/${membership.tenant_id}/portfolios/${portfolio.id}/`,
        portfolioSchema,
        { method: "PATCH", body },
      ),
    onSuccess,
  });
  return (
    <form onSubmit={(event) => event.preventDefault()}>
      <h2>Editar carteira</h2>
      <label>
        Nome da carteira
        <input required {...form.register("name")} />
      </label>
      <label>
        Situação da carteira
        <select {...form.register("status")}>
          <option value="ACTIVE">Ativa</option>
          <option value="INACTIVE">Inativa</option>
        </select>
      </label>
      <Confirm
        title="Salvar alterações da carteira"
        pending={mutation.isPending}
        onConfirm={() =>
          void form.handleSubmit((body) => mutation.mutate(body))()
        }
      />
      {mutation.isError && <Failure error={mutation.error} />}
    </form>
  );
}
