import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { z } from "zod";
import { useBoundary } from "../../shared/boundary";
import { page } from "../../shared/contracts";
import { Button, Failure } from "../../shared/ui";
export default function ScopeSelect({
  tenantId,
  resource,
  value,
  onChange,
}: {
  tenantId: string;
  resource: "creditors" | "portfolios" | "contracts";
  value: string;
  onChange: (value: string) => void;
}) {
  const { api, epoch } = useBoundary();
  const [offset, setOffset] = useState(0);
  const [selectedLabel, setSelectedLabel] = useState("");
  const schema = z.object({
    id: z.uuid(),
    name: z.string().optional(),
    legal_name: z.string().optional(),
    external_reference: z.string().optional(),
  });
  const query = useQuery({
    queryKey: [epoch, "scope-options", resource, offset],
    queryFn: ({ signal }) =>
      api.request(
        `/api/v1/tenants/${tenantId}/${resource}/?offset=${offset}&limit=20`,
        page(schema),
        { signal },
      ),
  });
  return (
    <div>
      <label>
        {resource === "creditors"
          ? "Credor"
          : resource === "contracts"
            ? "Contrato"
            : "Carteira"}
        <select
          value={value}
          disabled={query.isPending}
          onChange={(event) => {
            setSelectedLabel(event.target.selectedOptions[0].text);
            onChange(event.target.value);
          }}
        >
          <option value="">Todos os autorizados</option>
          {value && !query.data?.results.some((item) => item.id === value) && (
            <option value={value}>{selectedLabel}</option>
          )}
          {query.data?.results.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name ?? item.legal_name ?? item.external_reference}
            </option>
          ))}
        </select>
      </label>
      <div className="actions">
        <Button
          variant="secondary"
          type="button"
          disabled={!offset}
          onClick={() => setOffset(offset - 20)}
        >
          Anteriores
        </Button>
        <Button
          variant="secondary"
          type="button"
          disabled={!query.data || offset + 20 >= query.data.count}
          onClick={() => setOffset(offset + 20)}
        >
          Mais opções
        </Button>
      </div>
      {query.isError && <Failure error={query.error} />}
    </div>
  );
}
