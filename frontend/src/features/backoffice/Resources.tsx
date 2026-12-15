import { portfolioSchema, debtSchema, policySchema } from "./contracts";
import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useBoundary } from "../../shared/boundary";
import { page } from "../../shared/contracts";
import { money } from "../../shared/money";
import { Button, Card, Empty, Failure, Loading, Pager } from "../../shared/ui";
import type { Membership } from "./Backoffice";
import {
  PortfolioForm,
  ImportForm,
  PolicyCreate,
  PolicyVersions,
  BalanceForm,
} from "./commands";
import PortfolioEditor from "./PortfolioEditor";
import DebtCreate from "./DebtCreate";
export default function Resources({
  kind,
  membership,
}: {
  kind: "portfolios" | "debts" | "policies" | "imports";
  membership: Membership;
}) {
  const { api, epoch } = useBoundary();
  const [offset, setOffset] = useState(0);
  const [status, setStatus] = useState("");
  const [selected, setSelected] = useState("");
  const details = useRef<HTMLDivElement>(null);
  function showDetails() {
    details.current?.focus({ preventScroll: true });
    details.current?.scrollIntoView({ block: "start", behavior: "smooth" });
  }
  useEffect(() => {
    if (selected) showDetails();
  }, [selected]);
  const [creating, setCreating] = useState(false);
  const permission =
    kind === "imports"
      ? "debt:import"
      : `${kind === "policies" ? "policy" : kind === "portfolios" ? "portfolio" : "debt"}:list`;
  const schema =
    kind === "portfolios" || kind === "imports"
      ? portfolioSchema
      : kind === "debts"
        ? debtSchema
        : policySchema;
  const resource = kind === "imports" ? "portfolios" : kind;
  const query = useQuery({
    queryKey: [epoch, resource, offset, status],
    queryFn: ({ signal }) =>
      api.request(
        `/api/v1/tenants/${membership.tenant_id}/${resource}/?offset=${offset}&limit=20${status ? `&status=${status}` : ""}`,
        page(schema),
        { signal },
      ),
    enabled: membership.permissions.includes(permission),
  });
  const titles = {
    portfolios: "Carteiras",
    debts: "Dívidas",
    policies: "Políticas comerciais",
    imports: "Importar carteira",
  };
  if (!membership.permissions.includes(permission))
    return <p role="alert">Acesso negado.</p>;
  return (
    <>
      <h1>{titles[kind]}</h1>
      <p className="muted">
        Informações autorizadas da organização selecionada.
      </p>
      {kind !== "policies" && kind !== "imports" && (
        <label>
          Estado
          <select
            value={status}
            onChange={(event) => {
              setOffset(0);
              setSelected("");
              setStatus(event.target.value);
            }}
          >
            <option value="">Todos</option>
            {(kind === "debts"
              ? ["OPEN", "SETTLED", "CANCELLED"]
              : ["ACTIVE", "INACTIVE"]
            ).map((item) => (
              <option key={item}>{item}</option>
            ))}
          </select>
        </label>
      )}
      {((kind === "debts" && membership.permissions.includes("debt:create")) ||
        (kind === "portfolios" &&
          membership.permissions.includes("portfolio:create")) ||
        (kind === "policies" &&
          membership.permissions.includes("policy:create"))) && (
        <Button onClick={() => setCreating(!creating)}>
          {creating
            ? "Fechar formulário"
            : kind === "policies"
              ? "Criar política"
              : kind === "debts"
                ? "Cadastrar dívida"
                : "Criar carteira"}
        </Button>
      )}
      {creating &&
        (kind === "portfolios" ? (
          <PortfolioForm
            membership={membership}
            onSuccess={() => {
              setCreating(false);
              void query.refetch();
            }}
          />
        ) : kind === "debts" ? (
          <DebtCreate
            membership={membership}
            onSuccess={() => {
              setCreating(false);
              void query.refetch();
            }}
          />
        ) : (
          <PolicyCreate
            membership={membership}
            onSuccess={() => {
              setCreating(false);
              void query.refetch();
            }}
          />
        ))}
      {query.isPending ? (
        <Loading />
      ) : query.isError ? (
        <Failure error={query.error} retry={() => void query.refetch()} />
      ) : (
        <>
          {query.data.count === 0 ? (
            <Empty />
          ) : (
            <div className="table-wrap">
              <table>
                <caption>{titles[kind]}</caption>
                <thead>
                  <tr>
                    <th>Referência</th>
                    <th>Informações</th>
                    <th>Estado</th>
                    <th>Ação</th>
                  </tr>
                </thead>
                <tbody>
                  {query.data.results.map((item) => (
                    <tr key={item.id}>
                      <td>{item.external_reference}</td>
                      <td>
                        {"name" in item
                          ? item.name
                          : money(item.outstanding_amount)}
                      </td>
                      <td>
                        {"status" in item
                          ? item.status
                          : item.enabled
                            ? "Ativa"
                            : "Inativa"}
                      </td>
                      <td>
                        <Button
                          variant="secondary"
                          aria-expanded={selected === item.id}
                          aria-controls={
                            selected === item.id
                              ? "resource-details"
                              : undefined
                          }
                          onClick={() => {
                            setSelected(item.id);
                            if (selected === item.id) showDetails();
                          }}
                        >
                          {kind === "imports"
                            ? "Selecionar carteira"
                            : "Consultar"}
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <Pager
            offset={offset}
            count={query.data.count}
            onChange={(value) => {
              setSelected("");
              setOffset(value);
            }}
          />
          <div
            id="resource-details"
            ref={details}
            tabIndex={-1}
            role={selected ? "region" : undefined}
            aria-label={selected ? "Detalhes da consulta" : undefined}
          >
            {selected &&
              query.data.results
                .filter((item) => item.id === selected)
                .map((item) => (
                  <Card key={item.id}>
                    <h2>
                      {"name" in item ? item.name : item.external_reference}
                    </h2>
                    <p>Identificador: {item.id}</p>
                    <p>Credor: {item.creditor_id}</p>
                    {kind === "imports" ? (
                      <ImportForm
                        membership={membership}
                        portfolioId={item.id}
                      />
                    ) : "outstanding_amount" in item ? (
                      <>
                        <p>Saldo informado: {money(item.outstanding_amount)}</p>
                        <p>Vencimento: {item.due_date}</p>
                        {item.status === "OPEN" &&
                          membership.permissions.includes(
                            "debt:balance:update",
                          ) && (
                            <BalanceForm
                              membership={membership}
                              debtId={item.id}
                              version={item.balance_version}
                              onSuccess={() => void query.refetch()}
                            />
                          )}
                      </>
                    ) : "latest_version" in item ? (
                      <PolicyVersions
                        membership={membership}
                        policy={item}
                        onSuccess={() => void query.refetch()}
                      />
                    ) : (
                      <>
                        <p>Situação: {item.status}</p>
                        {membership.permissions.includes("portfolio:update") &&
                          "name" in item && (
                            <PortfolioEditor
                              membership={membership}
                              portfolio={item}
                              onSuccess={() => void query.refetch()}
                            />
                          )}
                      </>
                    )}
                  </Card>
                ))}
          </div>
        </>
      )}
    </>
  );
}
