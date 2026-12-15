import { lazy, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { Link, NavLink, Route, Routes } from "react-router-dom";
import { z } from "zod";
import { useBoundary, Boundary } from "../../shared/boundary";
import { ApiClient, ApiError } from "../../shared/api";
import { me } from "../../shared/contracts";
import { Button, Card, Failure, Loading, LogoutState } from "../../shared/ui";
import Resources from "./Resources";
const Dashboard = lazy(() => import("./Dashboard"));
const loginSchema = z.object({
  username: z.string().min(1).max(150),
  password: z.string().min(1).max(4096),
});
export type Membership = z.infer<typeof me>["memberships"][number];
export default function Backoffice() {
  const { api, epoch, reset } = useBoundary();
  const [selected, setSelected] = useState("");
  const context = useQuery({
    queryKey: [epoch, "staff-session"],
    queryFn: ({ signal }) =>
      api.request("/api/v1/auth/context/", me, { signal }),
  });
  const [signingOut, setSigningOut] = useState(false);
  const logout = useMutation({
    mutationFn: () =>
      new ApiClient().request("/api/v1/auth/logout/", z.undefined(), {
        method: "POST",
      }),
    onSuccess: reset,
  });
  const membership =
    context.data?.memberships.find((item) => item.tenant_id === selected) ??
    context.data?.memberships[0];
  return (
    <>
      <header>
        <Link to="/" className="brand">
          negocia<span> ai</span>
        </Link>
        <span>Gestão de recuperação</span>
        {context.data && (
          <div className="actions">
            <span>{context.data.username}</span>
            <Button
              variant="secondary"
              disabled={logout.isPending}
              onClick={() => {
                setSigningOut(true);
                api.retire();
                logout.mutate();
              }}
            >
              Sair
            </Button>
          </div>
        )}
      </header>
      {signingOut ? (
        <main id="main" tabIndex={-1}>
          <LogoutState
            error={logout.isError ? logout.error : null}
            retry={() => logout.mutate()}
          />
        </main>
      ) : context.isPending ? (
        <main id="main" tabIndex={-1}>
          <Loading />
        </main>
      ) : context.isError ? (
        <main id="main" tabIndex={-1}>
          {context.error instanceof ApiError && context.error.status === 403 ? (
            <Login onSuccess={reset} />
          ) : (
            <Failure
              error={context.error}
              retry={() => void context.refetch()}
            />
          )}
        </main>
      ) : !membership ? (
        <main id="main" tabIndex={-1}>
          <h1>Acesso não disponível</h1>
          <p>Você não possui vínculo ativo com uma organização.</p>
        </main>
      ) : (
        <>
          <div
            className="scope"
            role="region"
            aria-label="Contexto de organização"
          >
            <label>
              Organização
              <select
                value={membership.tenant_id}
                onChange={(event) => setSelected(event.target.value)}
              >
                {context.data.memberships.map((item) => (
                  <option key={item.tenant_id} value={item.tenant_id}>
                    {item.tenant_name}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <Boundary
            key={`${context.data.username}:${membership.tenant_id}:${membership.permissions.join(",")}`}
            area={membership.tenant_id}
          >
            <Workspace membership={membership} />
          </Boundary>
        </>
      )}
      <footer>Negocia AI · Backoffice · Release 1.1</footer>
    </>
  );
}
function Workspace({ membership }: { membership: Membership }) {
  const items = [
    ["dashboard", "Recuperação", "dashboard:read"],
    ["portfolios", "Carteiras", "portfolio:list"],
    ["debts", "Dívidas", "debt:list"],
    ["imports", "Importações", "debt:import"],
    ["policies", "Políticas", "policy:list"],
  ];
  return (
    <div className="shell">
      <aside>
        <nav aria-label="Gestão">
          {items
            .filter((item) => membership.permissions.includes(item[2]))
            .map((item) => (
              <NavLink key={item[0]} to={`/backoffice/${item[0]}`}>
                {item[1]}
              </NavLink>
            ))}
        </nav>
      </aside>
      <main id="main" tabIndex={-1}>
        <p className="eyebrow">{membership.tenant_name} / GESTÃO</p>
        <Routes>
          <Route
            path="dashboard"
            element={
              membership.permissions.includes("dashboard:read") ? (
                <Dashboard membership={membership} />
              ) : (
                <p role="alert">Acesso negado.</p>
              )
            }
          />
          <Route
            path="portfolios/*"
            element={<Resources kind="portfolios" membership={membership} />}
          />
          <Route
            path="debts/*"
            element={<Resources kind="debts" membership={membership} />}
          />
          <Route
            path="policies/*"
            element={<Resources kind="policies" membership={membership} />}
          />
          <Route
            path="imports/*"
            element={<Resources kind="imports" membership={membership} />}
          />
          <Route
            path="*"
            element={
              <>
                <h1>Visão clara. Gestão responsável.</h1>
                <p>
                  Selecione uma área para consultar as informações da sua
                  organização.
                </p>
              </>
            }
          />
        </Routes>
      </main>
    </div>
  );
}
function Login({ onSuccess }: { onSuccess: () => void }) {
  const { api } = useBoundary();
  const form = useForm<z.infer<typeof loginSchema>>({
    resolver: zodResolver(loginSchema),
  });
  const mutation = useMutation({
    mutationFn: (values: z.infer<typeof loginSchema>) =>
      api.request(
        "/api/v1/auth/login/",
        z.object({ authenticated: z.literal(true), username: z.string() }),
        { method: "POST", body: values },
      ),
    onSuccess,
  });
  return (
    <Card>
      <span className="eyebrow">ACESSO À EQUIPE</span>
      <h1>Bem-vindo ao backoffice</h1>
      <p>Entre com a conta fornecida pela sua organização.</p>
      <form onSubmit={form.handleSubmit((values) => mutation.mutate(values))}>
        <label>
          Usuário
          <input
            autoComplete="username"
            {...form.register("username")}
            required
          />
        </label>
        <label>
          Senha
          <input
            type="password"
            autoComplete="current-password"
            {...form.register("password")}
            required
          />
        </label>
        <Button disabled={mutation.isPending}>
          {mutation.isPending ? "Entrando…" : "Entrar"}
        </Button>
        {mutation.isError && <Failure error={mutation.error} />}
      </form>
    </Card>
  );
}
