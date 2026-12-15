import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { Boundary } from "../src/shared/boundary";
import Backoffice from "../src/features/backoffice/Backoffice";
const a = "00000000-0000-4000-8000-000000000001";
const b = "00000000-0000-4000-8000-000000000002";
function mount(path = "/backoffice") {
  render(
    <MemoryRouter initialEntries={[path]}>
      <Boundary area="staff">
        <Routes>
          <Route path="/backoffice/*" element={<Backoffice />} />
        </Routes>
      </Boundary>
    </MemoryRouter>,
  );
}
const identity = {
  username: "staff-synthetic",
  memberships: [
    {
      tenant_id: a,
      tenant_name: "Alfa",
      role: "MANAGER",
      permissions: [
        "portfolio:list",
        "debt:list",
        "policy:list",
        "dashboard:read",
      ],
    },
    {
      tenant_id: b,
      tenant_name: "Beta",
      role: "OPERATOR",
      permissions: ["debt:list"],
    },
  ],
};
const debt = (name: string) => ({
  id: a,
  creditor_id: a,
  portfolio_id: a,
  external_reference: name,
  outstanding_amount: "100.00",
  balance_version: 1,
  status: "OPEN",
  due_date: "2026-12-01",
});
afterEach(() => vi.unstubAllGlobals());
it("does not grant a workspace when staff has no active memberships", async () => {
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValue(Response.json({ username: "none", memberships: [] })),
  );
  mount();
  expect(await screen.findByText("Acesso não disponível")).toBeVisible();
  expect(screen.queryByRole("navigation")).toBeNull();
});
it("shows login for unauthenticated staff and masks the password", async () => {
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValue(
        Response.json({ code: "not_authenticated" }, { status: 403 }),
      ),
  );
  mount();
  expect(await screen.findByText("Bem-vindo ao backoffice")).toBeVisible();
  expect(screen.getByLabelText("Senha")).toHaveAttribute("type", "password");
});
it("fails closed on unavailable identity service", async () => {
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValue(
        Response.json({ code: "unavailable" }, { status: 503 }),
      ),
  );
  mount();
  expect(await screen.findByRole("alert")).toHaveTextContent("indisponível");
  expect(screen.queryByText("Recuperação")).toBeNull();
});
it("only displays menus from backend capabilities", async () => {
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValue(
        Response.json({ ...identity, memberships: [identity.memberships[1]] }),
      ),
  );
  mount();
  expect(await screen.findByRole("link", { name: "Dívidas" })).toBeVisible();
  expect(screen.queryByRole("link", { name: "Recuperação" })).toBeNull();
});
it("discards late tenant A data after selecting tenant B", async () => {
  let release: (response: Response) => void = () => {};
  const fetch = vi.fn((path: string) => {
    if (path.includes("/auth/context/"))
      return Promise.resolve(Response.json(identity));
    if (path.includes(`/tenants/${a}/`))
      return new Promise<Response>((resolve) => {
        release = resolve;
      });
    return Promise.resolve(
      Response.json({
        count: 1,
        offset: 0,
        limit: 20,
        results: [debt("dívida-beta")],
      }),
    );
  });
  vi.stubGlobal("fetch", fetch);
  mount("/backoffice/debts");
  await userEvent
    .setup()
    .selectOptions(
      await screen.findByRole("combobox", { name: "Organização" }),
      b,
    );
  expect(await screen.findByText("dívida-beta")).toBeVisible();
  release(
    Response.json({
      count: 1,
      offset: 0,
      limit: 20,
      results: [debt("dívida-alfa-atrasada")],
    }),
  );
  await waitFor(() =>
    expect(screen.queryByText("dívida-alfa-atrasada")).toBeNull(),
  );
  expect(screen.getByText("dívida-beta")).toBeVisible();
});
it("renders a scoped portfolio table without inventing management grants", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string) =>
      Promise.resolve(
        Response.json(
          path.includes("/auth/context/")
            ? identity
            : {
                count: 1,
                offset: 0,
                limit: 20,
                results: [
                  {
                    id: a,
                    creditor_id: a,
                    name: "Carteira sintética",
                    external_reference: "carteira-v1",
                    status: "ACTIVE",
                  },
                ],
              },
        ),
      ),
    ),
  );
  mount("/backoffice/portfolios");
  expect(await screen.findByText("Carteira sintética")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Criar carteira" })).toBeNull();
});

it("brings consulted debt details into view and focuses the panel", async () => {
  const scrollIntoView = vi.fn();
  const original = HTMLElement.prototype.scrollIntoView;
  HTMLElement.prototype.scrollIntoView = scrollIntoView;
  try {
    vi.stubGlobal(
      "fetch",
      vi.fn((path: string) =>
        Promise.resolve(
          Response.json(
            path.includes("/auth/context/")
              ? identity
              : {
                  count: 1,
                  offset: 0,
                  limit: 20,
                  results: [debt("sim700-div-000001")],
                },
          ),
        ),
      ),
    );
    mount("/backoffice/debts");
    const consult = await screen.findByRole("button", { name: "Consultar" });
    await userEvent.setup().click(consult);
    const panel = screen.getByRole("region", { name: "Detalhes da consulta" });
    expect(panel).toHaveFocus();
    expect(panel).toHaveTextContent("sim700-div-000001");
    expect(panel).toHaveTextContent("Saldo informado:");
    expect(scrollIntoView).toHaveBeenCalledWith({
      block: "start",
      behavior: "smooth",
    });
    expect(consult).toHaveAttribute("aria-expanded", "true");
    await userEvent.setup().click(consult);
    expect(panel).toHaveFocus();
    expect(scrollIntoView).toHaveBeenCalledTimes(2);
  } finally {
    HTMLElement.prototype.scrollIntoView = original;
  }
});
