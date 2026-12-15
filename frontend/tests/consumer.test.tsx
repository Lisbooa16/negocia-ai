import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { Boundary, useBoundary } from "../src/shared/boundary";
import Consumer from "../src/features/consumer/Consumer";
import Negotiation from "../src/features/consumer/Negotiation";
import { useQuery } from "@tanstack/react-query";
import { z } from "zod";
const id = "00000000-0000-4000-8000-000000000001";
const second = "00000000-0000-4000-8000-000000000002";
const third = "00000000-0000-4000-8000-000000000003";
const debt = {
  id,
  creditor_name: "Credor sintético",
  outstanding_amount: "1259.98",
  currency: "BRL",
  due_date: "2026-01-01",
  balance_version: 1,
};
const payments = [
  {
    kind: "CASH",
    index: null,
    sequence: 1,
    amount: "1000.00",
    due_date: "2027-01-01",
  },
];
const terms = {
  creditor_name: "Credor sintético",
  debt_reference: "referencia",
  session_id: id,
  session_version: 2,
  revision_id: second,
  option_id: third,
  schema_version: 1,
  original_amount: "1259.98",
  exact_total: "1000.00001",
  payable_total: "1000.00",
  conversion_adjustment: "-0.00001",
  down_payment: "0.00",
  mode: "CASH",
  expires_at: "2027-01-01T00:00:00Z",
  consent_text: "Concordo com estes termos específicos.",
  payments,
};
function mountConsumer() {
  render(
    <MemoryRouter initialEntries={["/consumer"]}>
      <Boundary area="consumer">
        <Consumer />
      </Boundary>
    </MemoryRouter>,
  );
}
afterEach(() => vi.unstubAllGlobals());
it("keeps financial content hidden while session verification is pending", () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(() => new Promise(() => {})),
  );
  mountConsumer();
  expect(screen.getByRole("status")).toBeVisible();
  expect(screen.queryByText("Suas dívidas")).toBeNull();
});
it("renders unavailability without fabricating an identification form", async () => {
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValue(
        Response.json({ code: "consumer_access_unavailable" }, { status: 503 }),
      ),
  );
  mountConsumer();
  expect(await screen.findByRole("alert")).toHaveTextContent("indisponível");
  expect(screen.queryByRole("textbox")).toBeNull();
});
it("requires authenticated identity and displays only the authorized debt", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string) =>
      Promise.resolve(
        Response.json(
          path.includes("/auth/session/")
            ? { authenticated: true, identity_scope: id }
            : { count: 1, offset: 0, limit: 20, results: [debt] },
        ),
      ),
    ),
  );
  mountConsumer();
  expect(await screen.findByText("Credor sintético")).toBeVisible();
  expect(screen.getByText("R$ 1.259,98")).toBeVisible();
});
it("shows an empty result without treating it as unavailable", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string) =>
      Promise.resolve(
        Response.json(
          path.includes("/auth/session/")
            ? { authenticated: true, identity_scope: id }
            : { count: 0, offset: 0, limit: 20, results: [] },
        ),
      ),
    ),
  );
  mountConsumer();
  expect(await screen.findByText("Nenhum registro encontrado")).toBeVisible();
  expect(screen.queryByRole("alert")).toBeNull();
});
it("shows neutral verification for expired session", async () => {
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValue(
        Response.json({ code: "invalid_credentials" }, { status: 403 }),
      ),
  );
  mountConsumer();
  expect(await screen.findByText("Verifique sua identidade")).toBeVisible();
  expect(screen.queryByText("Credor sintético")).toBeNull();
});
it("starts consent unchecked and submits only the canonical acceptance contract", async () => {
  const fetch = vi.fn((path: string) => {
    if (path.endsWith("/auth/csrf/"))
      return Promise.resolve(Response.json({ csrf_token: "masked" }));
    if (path.endsWith("/terms/"))
      return Promise.resolve(
        Response.json({ terms, terms_hash: "a".repeat(64) }),
      );
    if (path.includes("/agreements/?"))
      return Promise.resolve(
        Response.json({ count: 0, offset: 0, limit: 20, results: [] }),
      );
    if (path.endsWith("/accept/"))
      return Promise.resolve(
        Response.json({ code: "version_conflict" }, { status: 409 }),
      );
    if (path.endsWith("/offers/current/"))
      return Promise.resolve(
        Response.json({
          id: second,
          status: "CURRENT",
          session_version: 2,
          expires_at: "2027-01-01T00:00:00Z",
          options: [
            {
              id: third,
              mode: "CASH",
              discount_pct: "10.00",
              exact_total: "1000.00001",
              payable_total: "1000.00",
              rounding_adjustment: "-0.00001",
              down_payment: "0.00",
              payments,
            },
          ],
        }),
      );
    return Promise.resolve(
      Response.json({
        id,
        debt_id: id,
        version: 2,
        status: "OFFER_GENERATED",
        expires_at: "2027-01-01T00:00:00Z",
        expired: false,
      }),
    );
  });
  vi.stubGlobal("fetch", fetch);
  render(
    <MemoryRouter initialEntries={[`/consumer/negotiations/${id}`]}>
      <Boundary area="consumer">
        <Routes>
          <Route
            path="/consumer/negotiations/:sessionId"
            element={<Negotiation />}
          />
        </Routes>
      </Boundary>
    </MemoryRouter>,
  );
  const user = userEvent.setup();
  await user.click(
    await screen.findByRole("button", { name: "Revisar termos" }),
  );
  expect(await screen.findByRole("checkbox")).not.toBeChecked();
  expect(
    screen.getByRole("button", { name: "Confirmar acordo" }),
  ).toBeDisabled();
  await user.click(screen.getByRole("checkbox"));
  await user.click(screen.getByRole("button", { name: "Confirmar acordo" }));
  await waitFor(() => expect(screen.getByRole("checkbox")).not.toBeChecked());
  const call = fetch.mock.calls.find(([path]) => path.endsWith("/accept/"));
  expect(call).toBeDefined();
  expect(await screen.findByText(/As informações mudaram/)).toBeVisible();
});
function ScopeProbe() {
  const { epoch, reset } = useBoundary();
  return (
    <>
      <p>{epoch}</p>
      <button onClick={reset}>Trocar escopo</button>
    </>
  );
}
it("creates a fresh identity boundary after scope reset", async () => {
  const user = userEvent.setup();
  render(
    <Boundary area="staff">
      <ScopeProbe />
    </Boundary>,
  );
  const before = screen.getByText(/^staff:/).textContent;
  await user.click(screen.getByText("Trocar escopo"));
  expect(screen.getByText(/^staff:/).textContent).not.toBe(before);
});
it("keeps financial data hidden when server logout cannot be confirmed", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string) => {
      if (path.endsWith("/auth/logout/"))
        return Promise.resolve(
          Response.json({ code: "unavailable" }, { status: 503 }),
        );
      if (path.endsWith("/auth/csrf/"))
        return Promise.resolve(Response.json({ csrf_token: "masked" }));
      return Promise.resolve(
        Response.json(
          path.includes("/auth/session/")
            ? { authenticated: true, identity_scope: id }
            : { count: 1, offset: 0, limit: 20, results: [debt] },
        ),
      );
    }),
  );
  mountConsumer();
  await screen.findByText("Credor sintético");
  await userEvent.setup().click(screen.getByRole("button", { name: "Sair" }));
  expect(await screen.findByText("Dados ocultados")).toBeVisible();
  expect(screen.queryByText("Credor sintético")).toBeNull();
  expect(screen.queryByText("R$ 1.259,98")).toBeNull();
});
function DeniedProbe() {
  const { api } = useBoundary();
  useQuery({
    queryKey: ["private-probe"],
    queryFn: ({ signal }) =>
      api.request("/api/v1/consumer/debts/", z.unknown(), { signal }),
  });
  return <p>Consultando acesso privado</p>;
}
it("retires the entire financial boundary after authorization is revoked", async () => {
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValue(
        Response.json({ code: "invalid_credentials" }, { status: 403 }),
      ),
  );
  render(
    <Boundary area="consumer">
      <DeniedProbe />
    </Boundary>,
  );
  expect(await screen.findByText("Sessão não autorizada")).toBeVisible();
  expect(screen.queryByText("Consultando acesso privado")).toBeNull();
});
