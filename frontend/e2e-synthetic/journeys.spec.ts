import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { z } from "zod";
import { expect, test } from "./fixtures";
import type { Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
function control(...args: string[]) {
  return execFileSync(
    "uv",
    ["run", "python", "tests/e2e_control.py", ...args],
    { cwd: fileURLToPath(new URL("../..", import.meta.url)), encoding: "utf8" },
  );
}
function fixtureFor(mode = "success") {
  return z
    .object({
      grant: z.string(),
      debt_id: z.uuid(),
      session_id: z.uuid(),
      tenant_id: z.uuid(),
    })
    .parse(JSON.parse(control("fixture", mode).trim().split("\n").at(-1)!));
}
test("real consumer negotiation, explicit consent, receipt and payment gate", async ({
  page,
}) => {
  test.setTimeout(90000);
  const fixture = fixtureFor();
  const csrf = await page.request.get("/api/v1/consumer/auth/csrf/");
  expect(csrf.status()).toBe(200);
  const { csrf_token } = await csrf.json();
  const exchange = await page.request.post("/api/v1/consumer/auth/exchange/", {
    data: { token: fixture.grant },
    headers: { "X-CSRFToken": csrf_token },
  });
  expect(exchange.status()).toBe(200);
  await page.goto("/consumer");
  await expect(
    page.getByRole("heading", { name: "Suas dívidas" }),
  ).toBeVisible();
  await page.screenshot({
    path: `test-results-synthetic/consumer-debts-${test.info().project.name}.png`,
    fullPage: true,
  });
  await page.goto(`/consumer/negotiations/${fixture.session_id}`);
  await expect(
    page.getByRole("heading", { name: "Uma proposta para recomeçar" }),
  ).toBeVisible();
  const beforeOffer = await (
    await page.request.get(
      `/api/v1/consumer/negotiations/${fixture.session_id}/offers/current/`,
    )
  ).json();
  await page
    .getByLabel("Orçamento mensal (R$, use ponto decimal)")
    .fill("1000.00");
  await page.getByLabel("Orçamento para entrada (R$)").fill("0.00");
  const counterResponse = page.waitForResponse(
    (response) =>
      response.url().endsWith("/offers/counter/") &&
      response.request().method() === "POST",
  );
  await page.getByRole("button", { name: "Consultar novas propostas" }).click();
  const counter = await counterResponse;
  expect(counter.status()).toBe(200);
  expect((await counter.json()).id).not.toBe(beforeOffer.id);
  await page.getByRole("button", { name: "Revisar termos" }).first().click();
  await expect(page.getByRole("checkbox")).not.toBeChecked();
  await expect(
    page.getByRole("button", { name: "Confirmar acordo" }),
  ).toBeDisabled();
  await page.screenshot({
    path: `test-results-synthetic/consumer-review-${test.info().project.name}.png`,
    fullPage: true,
  });
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Confirmar acordo" }).click();
  await expect(
    page.getByRole("heading", { name: "Seu acordo", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Comprovante do acordo" }),
  ).toBeVisible();
  const agreementId = page.url().split("/").at(-1);
  const persisted = await page.request.get(
    `/api/v1/consumer/agreements/${agreementId}/`,
  );
  expect(persisted.status()).toBe(200);
  expect((await persisted.json()).status).toBe("PENDING_PAYMENT");
  await page.screenshot({
    path: `test-results-synthetic/consumer-agreement-${test.info().project.name}.png`,
    fullPage: true,
  });
  let created = 0;
  while (
    await page.getByRole("button", { name: "Consultar cobrança Pix" }).count()
  ) {
    await page
      .getByRole("button", { name: "Consultar cobrança Pix" })
      .first()
      .click();
    await expect(page.getByLabel("Código Pix copia e cola")).toHaveCount(
      ++created,
    );
  }
  const current = await (
    await page.request.get(
      `/api/v1/consumer/agreements/${agreementId}/charges/current/`,
    )
  ).json();
  const references = z.array(z.object({ id: z.uuid() })).parse(current);
  expect(references).toHaveLength(created);
  for (const reference of references)
    control("confirm", agreementId!, reference.id);
  await page.reload();
  await expect(
    page.getByRole("heading", { name: "Seu acordo", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText("Situação: SETTLED", { exact: true }),
  ).toBeVisible();
  expect(
    (
      await (
        await page.request.get(`/api/v1/consumer/agreements/${agreementId}/`)
      ).json()
    ).receipt,
  ).toEqual((await persisted.json()).receipt);
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  await page.getByRole("button", { name: "Sair", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Verifique sua identidade" }),
  ).toBeVisible();
});
test("real staff login, authorized resources and exact dashboard", async ({
  page,
}) => {
  await page.goto("/backoffice");
  await page.getByLabel("Usuário", { exact: true }).fill("browser-manager");
  await page.getByLabel("Senha").fill("synthetic-browser-only");
  await page.getByRole("button", { name: "Entrar", exact: true }).click();
  await expect(
    page.getByRole("combobox", { name: "Organização" }),
  ).toBeVisible();
  await page.getByRole("link", { name: "Carteiras", exact: true }).click();
  await expect(page.getByRole("table")).toBeVisible();
  await page.screenshot({
    path: `test-results-synthetic/backoffice-portfolios-${test.info().project.name}.png`,
    fullPage: true,
  });
  await page.getByRole("link", { name: "Políticas", exact: true }).click();
  await page
    .getByRole("button", { name: "Consultar", exact: true })
    .first()
    .click();
  await expect(
    page.getByRole("heading", { name: "Versão 1 · PUBLISHED" }),
  ).toBeVisible();
  await page.screenshot({
    path: `test-results-synthetic/backoffice-policies-${test.info().project.name}.png`,
    fullPage: true,
  });
  await page.getByRole("link", { name: "Recuperação", exact: true }).click();
  await page.getByLabel("De", { exact: true }).fill("2026-01-01");
  await page.getByLabel("Até", { exact: true }).fill("2026-12-31");
  await page.getByRole("button", { name: "Aplicar período" }).click();
  await expect(
    page.getByRole("heading", { name: "Valor acordado" }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Recebido bruto" }),
  ).toBeVisible();
  await page.screenshot({
    path: `test-results-synthetic/backoffice-dashboard-${test.info().project.name}.png`,
    fullPage: true,
  });
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  await page.getByRole("button", { name: "Sair", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Bem-vindo ao backoffice" }),
  ).toBeVisible();
});

async function verified(page: Page, fixture: ReturnType<typeof fixtureFor>) {
  const csrf = await (
    await page.request.get("/api/v1/consumer/auth/csrf/")
  ).json();
  expect(
    (
      await page.request.post("/api/v1/consumer/auth/exchange/", {
        data: { token: fixture.grant },
        headers: { "X-CSRFToken": csrf.csrf_token },
      })
    ).status(),
  ).toBe(200);
}
async function review(page: Page, fixture: ReturnType<typeof fixtureFor>) {
  await page.goto(`/consumer/negotiations/${fixture.session_id}`);
  await page.getByRole("button", { name: "Revisar termos" }).first().click();
  await expect(page.getByRole("checkbox")).not.toBeChecked();
  await page.getByRole("checkbox").check();
}
test("lost acceptance response recovers exactly one persisted agreement", async ({
  page,
}) => {
  test.setTimeout(90000);
  const fixture = fixtureFor();
  await verified(page, fixture);
  await review(page, fixture);
  await page.route("**/accept/", async (route) => {
    const committed = await route.fetch();
    expect([200, 201]).toContain(committed.status());
    await route.abort("failed");
  });
  await page.getByRole("button", { name: "Confirmar acordo" }).click();
  await expect(
    page.getByRole("heading", { name: "Acordo formalizado" }),
  ).toBeVisible();
  const result = await (
    await page.request.get(
      `/api/v1/consumer/agreements/?session_id=${fixture.session_id}`,
    )
  ).json();
  expect(result.count).toBe(1);
  await page.getByRole("link", { name: "Acompanhar acordo existente" }).click();
  await expect(
    page.getByRole("heading", { name: "Comprovante do acordo" }),
  ).toBeVisible();
});
test("ambiguous charge remains unique and hides its code after reload", async ({
  page,
}) => {
  test.setTimeout(90000);
  const fixture = fixtureFor("unknown");
  await verified(page, fixture);
  await review(page, fixture);
  await page.getByRole("button", { name: "Confirmar acordo" }).click();
  await page.getByRole("button", { name: "Consultar cobrança Pix" }).click();
  await expect(page.getByRole("status")).toContainText("UNKNOWN");
  await expect(page.getByLabel("Código Pix copia e cola")).toHaveCount(0);
  const agreementId = page.url().split("/").at(-1);
  const before = await (
    await page.request.get(
      `/api/v1/consumer/agreements/${agreementId}/charges/current/`,
    )
  ).json();
  expect(before).toHaveLength(1);
  await page.reload();
  await expect(page.getByRole("status")).toContainText("UNKNOWN");
  await expect(
    page.getByRole("button", { name: "Consultar cobrança Pix" }),
  ).toHaveCount(0);
  const after = await (
    await page.request.get(
      `/api/v1/consumer/agreements/${agreementId}/charges/current/`,
    )
  ).json();
  expect(after).toEqual(before);
  await page.screenshot({
    path: `test-results-synthetic/consumer-unknown-${test.info().project.name}.png`,
    fullPage: true,
  });
});
test("verified consumer cannot read another tenant debt", async ({ page }) => {
  test.setTimeout(90000);
  const a = fixtureFor();
  const b = fixtureFor();
  await verified(page, a);
  expect(
    (await page.request.get(`/api/v1/consumer/debts/${b.debt_id}/`)).status(),
  ).toBe(404);
  await page.goto(`/consumer/debts/${b.debt_id}`);
  await expect(page.getByRole("alert")).toContainText("Recurso indisponível");
  await expect(
    page.getByRole("button", { name: "Consultar negociação" }),
  ).toHaveCount(0);
});

test("expired offer is rejected and refreshed terms require new consent", async ({
  page,
}) => {
  test.setTimeout(90000);
  const fixture = fixtureFor();
  await verified(page, fixture);
  await review(page, fixture);
  control("advance", "90000");
  await page.getByRole("button", { name: "Confirmar acordo" }).click();
  await expect(
    page.getByRole("button", { name: "Revisar termos" }).first(),
  ).toBeDisabled();
  await expect(page.getByRole("checkbox")).toHaveCount(0);
  await page
    .getByRole("button", { name: "Consultar propostas atuais" })
    .click();
  await page.getByRole("button", { name: "Revisar termos" }).first().click();
  await expect(page.getByRole("checkbox")).not.toBeChecked();
  await expect(
    page.getByRole("button", { name: "Confirmar acordo" }),
  ).toBeDisabled();
  control("advance", "0");
});

test("down payment and 24 unequal residual installments retain server values", async ({
  page,
}) => {
  test.setTimeout(90000);
  const fixture = fixtureFor("installments24");
  await verified(page, fixture);
  const offers = await (
    await page.request.get(
      `/api/v1/consumer/negotiations/${fixture.session_id}/offers/current/`,
    )
  ).json();
  const options = z
    .array(
      z.object({
        mode: z.string(),
        down_payment: z.string(),
        payments: z.array(z.object({ kind: z.string(), amount: z.string() })),
      }),
    )
    .parse(offers.options);
  const index = options.findIndex((option) => option.mode === "INSTALLMENTS");
  const option = options[index];
  expect(option.down_payment).toBe("10.81");
  expect(
    option.payments.filter((payment) => payment.kind === "INSTALLMENT"),
  ).toHaveLength(24);
  expect(
    new Set(
      option.payments
        .filter((payment) => payment.kind === "INSTALLMENT")
        .map((payment) => payment.amount),
    ).size,
  ).toBeGreaterThan(1);
  await page.goto(`/consumer/negotiations/${fixture.session_id}`);
  await page.getByRole("button", { name: "Revisar termos" }).nth(index).click();
  await expect(page.getByRole("table").last().getByRole("row")).toHaveCount(26);
  await expect(page.getByRole("checkbox")).not.toBeChecked();
  await page.screenshot({
    path: `test-results-synthetic/consumer-installments-${test.info().project.name}.png`,
    fullPage: true,
  });
});
