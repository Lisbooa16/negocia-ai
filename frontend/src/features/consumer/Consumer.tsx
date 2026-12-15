import { dateOnly } from "../../shared/dates";
import { useState } from "react";
import { useQuery, useMutation } from "@tanstack/react-query";
import { Link, Route, Routes, useNavigate, useParams } from "react-router-dom";
import { z } from "zod";
import { Boundary, useBoundary } from "../../shared/boundary";
import { ApiClient, ApiError } from "../../shared/api";
import { agreementSummary, debt, page, session } from "../../shared/contracts";
import { money } from "../../shared/money";
import {
  Button,
  Card,
  Empty,
  Failure,
  Loading,
  Pager,
  LogoutState,
} from "../../shared/ui";
import Negotiation from "./Negotiation";
import Agreement from "./Agreement";

export default function Consumer() {
  const { api, epoch, reset } = useBoundary();
  const check = useQuery({
    queryKey: [epoch, "session"],
    queryFn: ({ signal }) =>
      api.request(
        "/api/v1/consumer/auth/session/",
        z.object({ authenticated: z.literal(true), identity_scope: z.uuid() }),
        { signal },
      ),
  });
  const [signingOut, setSigningOut] = useState(false);
  const logout = useMutation({
    mutationFn: () =>
      new ApiClient().request("/api/v1/consumer/auth/logout/", z.undefined(), {
        method: "POST",
      }),
    onSuccess: reset,
  });
  return (
    <>
      <header>
        <Link to="/" className="brand">
          negocia<span> ai</span>
        </Link>
        <span>Portal do consumidor</span>
        {check.isSuccess && (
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
        )}
      </header>
      <main id="main" tabIndex={-1}>
        {signingOut ? (
          <LogoutState
            error={logout.isError ? logout.error : null}
            retry={() => logout.mutate()}
          />
        ) : check.isPending ? (
          <Loading />
        ) : check.isError ? (
          check.error instanceof ApiError && check.error.status === 403 ? (
            <Card>
              <span className="eyebrow">ACESSO PROTEGIDO</span>
              <h1>Verifique sua identidade</h1>
              <p>
                A identificação e a entrega do código de verificação dependem de
                um provedor homologado. O acesso público está indisponível neste
                momento.
              </p>
              <p>Nenhum dado financeiro é exibido antes da autenticação.</p>
              <Button onClick={() => void check.refetch()}>
                Verificar sessão novamente
              </Button>
            </Card>
          ) : (
            <>
              <h1>Seu portal de negociação</h1>
              <Failure error={check.error} retry={() => void check.refetch()} />
              <p>
                O acesso público depende da homologação do serviço de
                identidade. Não forneça códigos ou dados pessoais a terceiros.
              </p>
            </>
          )
        ) : (
          <Boundary
            key={check.data.identity_scope}
            area={check.data.identity_scope}
          >
            <Routes>
              <Route path="debts/:debtId" element={<DebtDetail />} />
              <Route
                path="negotiations/:sessionId/*"
                element={<Negotiation />}
              />
              <Route path="agreements/:agreementId/*" element={<Agreement />} />
              <Route path="agreements" element={<Agreements />} />
              <Route path="*" element={<Debts />} />
            </Routes>
          </Boundary>
        )}
      </main>
      <footer>
        Negocia AI · Condições apresentadas pelo credor. Nenhum aceite
        automático.
      </footer>
    </>
  );
}
function Debts() {
  const { api, epoch } = useBoundary();
  const [offset, setOffset] = useState(0);
  const query = useQuery({
    queryKey: [epoch, "debts", offset],
    queryFn: ({ signal }) =>
      api.request(
        `/api/v1/consumer/debts/?offset=${offset}&limit=20`,
        page(debt),
        { signal },
      ),
  });
  return (
    <>
      <span className="eyebrow">SEU PRÓXIMO PASSO</span>
      <h1>Suas dívidas</h1>
      <Link to="/consumer/agreements">Consultar meus acordos</Link>
      <p className="muted">
        Consulte as informações e conheça as condições disponíveis para você.
      </p>
      {query.isPending ? (
        <Loading />
      ) : query.isError ? (
        <Failure error={query.error} />
      ) : (
        <>
          {!query.data.count && <Empty />}
          <div className="grid">
            {query.data.results.map((item) => (
              <Card key={item.id}>
                <h2>{item.creditor_name}</h2>
                <p className="muted">Saldo informado</p>
                <p className="amount">
                  {money(item.outstanding_amount, item.currency)}
                </p>
                <p>Vencimento informado: {dateOnly(item.due_date)}</p>
                <Link className="button" to={`/consumer/debts/${item.id}`}>
                  Consultar dívida
                </Link>
              </Card>
            ))}
          </div>
          <Pager
            offset={offset}
            count={query.data.count}
            onChange={setOffset}
          />
        </>
      )}
    </>
  );
}
function Agreements() {
  const { api, epoch } = useBoundary();
  const [offset, setOffset] = useState(0);
  const query = useQuery({
    queryKey: [epoch, "agreements", offset],
    queryFn: ({ signal }) =>
      api.request(
        `/api/v1/consumer/agreements/?offset=${offset}&limit=20`,
        page(agreementSummary),
        { signal },
      ),
  });
  return (
    <>
      <Link to="/consumer">← Suas dívidas</Link>
      <h1>Meus acordos</h1>
      {query.isPending ? (
        <Loading />
      ) : query.isError ? (
        <Failure error={query.error} />
      ) : (
        <>
          {!query.data.count && <Empty />}
          {query.data.results.map((item) => (
            <Card key={item.id}>
              <h2>Acordo {item.id}</h2>
              <p>
                {item.status} · {money(item.payable_total)}
              </p>
              <Link className="button" to={`/consumer/agreements/${item.id}`}>
                Acompanhar acordo
              </Link>
            </Card>
          ))}
          <Pager
            offset={offset}
            count={query.data.count}
            onChange={setOffset}
          />
        </>
      )}
    </>
  );
}
function DebtDetail() {
  const { debtId } = useParams();
  const { api, epoch } = useBoundary();
  const navigate = useNavigate();
  const [key] = useState(() => crypto.randomUUID());
  const query = useQuery({
    queryKey: [epoch, "debt", debtId],
    queryFn: ({ signal }) =>
      api.request(`/api/v1/consumer/debts/${debtId}/`, debt, { signal }),
  });
  const start = useMutation({
    mutationFn: () =>
      api.request(`/api/v1/consumer/debts/${debtId}/negotiations/`, session, {
        method: "POST",
        key,
      }),
    onSuccess: (result) => navigate(`/consumer/negotiations/${result.id}`),
  });
  return (
    <>
      <Link to="/consumer">← Suas dívidas</Link>
      <h1>Detalhes da dívida</h1>
      {query.isPending ? (
        <Loading />
      ) : query.isError ? (
        <Failure error={query.error} />
      ) : (
        <Card>
          <h2>{query.data.creditor_name}</h2>
          <p>Saldo informado</p>
          <p className="amount">{money(query.data.outstanding_amount)}</p>
          <p>
            Este saldo não representa uma oferta definitiva de quitação. A
            disponibilidade será verificada pelo credor.
          </p>
          <Button disabled={start.isPending} onClick={() => start.mutate()}>
            {start.isPending ? "Consultando…" : "Consultar negociação"}
          </Button>
        </Card>
      )}
      {start.isError && <Failure error={start.error} />}
    </>
  );
}
