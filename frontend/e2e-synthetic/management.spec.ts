import { expect, test } from "./fixtures";
test("manager creates portfolio, imports CSV and publishes immutable policy versions", async ({
  page,
}) => {
  test.setTimeout(90000);
  const ref = `browser-${Date.now()}`;
  await page.goto("/backoffice");
  await page.getByLabel("Usuário", { exact: true }).fill("browser-manager");
  await page.getByLabel("Senha").fill("synthetic-browser-only");
  await page.getByRole("button", { name: "Entrar", exact: true }).click();
  await page.getByRole("link", { name: "Carteiras", exact: true }).click();
  await page
    .getByRole("button", { name: "Criar carteira", exact: true })
    .click();
  await page
    .getByRole("combobox", { name: "Credor", exact: true })
    .selectOption({ index: 1 });
  await page.getByLabel("Referência", { exact: true }).fill(ref);
  await page
    .getByLabel("Nome", { exact: true })
    .fill("Carteira de teste browser");
  await page
    .getByRole("button", { name: "Criar carteira", exact: true })
    .last()
    .click();
  await expect(
    page.getByRole("cell", { name: ref, exact: true }),
  ).toBeVisible();
  await page.getByRole("link", { name: "Importações", exact: true }).click();
  await page
    .getByRole("row")
    .filter({ hasText: ref })
    .getByRole("button")
    .click();
  await page.getByLabel("Arquivo CSV").setInputFiles({
    name: "synthetic.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(
      `cpf,full_name,contract_reference,debt_reference,original_amount,outstanding_amount,due_date\n00000000191,Consumidor Sintetico Browser,${ref}-contract,${ref}-debt,100.00,100.00,2026-08-10\n`,
    ),
  });
  await page
    .getByRole("button", { name: "Importar arquivo", exact: true })
    .click();
  await page.getByRole("button", { name: "Confirmar", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("dívidas criadas");
  await page.screenshot({
    path: `test-results-synthetic/backoffice-import-${test.info().project.name}.png`,
    fullPage: true,
  });
  await page.getByRole("link", { name: "Dívidas", exact: true }).click();
  await page
    .getByRole("row")
    .filter({ hasText: `${ref}-debt` })
    .getByRole("button")
    .click();
  await page
    .getByLabel("Novo saldo (R$, ponto decimal)", { exact: true })
    .fill("120.00");
  await page
    .getByLabel("Referência única da atualização", { exact: true })
    .fill(`${ref}-update`);
  await page
    .getByRole("combobox", { name: "Motivo aprovado" })
    .selectOption("BALANCE_CORRECTION");
  await page
    .getByRole("button", { name: "Enviar atualização versionada" })
    .click();
  const balanceResponse = page.waitForResponse(
    (response) =>
      response.url().endsWith("/balance-updates/") &&
      response.request().method() === "POST",
  );
  await page.getByRole("button", { name: "Confirmar", exact: true }).click();
  const updated = await balanceResponse;
  expect([200, 201]).toContain(updated.status());
  expect((await updated.json()).snapshot.version).toBe(2);
  await page.getByRole("link", { name: "Políticas", exact: true }).click();
  await page
    .getByRole("button", { name: "Criar política", exact: true })
    .click();
  await page
    .getByRole("combobox", { name: "Credor", exact: true })
    .selectOption({ index: 1 });
  await page.getByLabel("Referência", { exact: true }).fill(`${ref}-policy`);
  await page.getByLabel("Nome", { exact: true }).fill("Política browser");
  await page.getByLabel("Prioridade", { exact: true }).fill("100");
  for (const [label, value] of [
    ["Desconto mínimo (%)", "0.00"],
    ["Desconto inicial (%)", "10.00"],
    ["Desconto máximo (%)", "60.00"],
    ["Máximo de parcelas", "12"],
    ["Parcela mínima (R$)", "1.00"],
    ["Entrada mínima (%)", "0.00"],
    ["Prazo máximo do primeiro pagamento (dias)", "30"],
    ["Validade da oferta (horas)", "24"],
  ])
    await page.getByLabel(label, { exact: true }).fill(value);
  await page
    .getByRole("button", { name: "Criar rascunho", exact: true })
    .click();
  await page
    .getByRole("row")
    .filter({ hasText: `${ref}-policy` })
    .getByRole("button")
    .click();
  await page
    .getByRole("button", { name: "Publicar versão 1", exact: true })
    .click();
  await page.getByRole("button", { name: "Confirmar", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Versão 1 · PUBLISHED", exact: true }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Criar nova versão", exact: true })
    .click();
  await page.getByLabel("Desconto inicial (%)", { exact: true }).fill("12.00");
  await page
    .getByLabel("Início de vigência (ISO com timezone, opcional)", {
      exact: true,
    })
    .fill(new Date(Date.now() + 3600000).toISOString());
  await page
    .getByRole("button", { name: "Registrar nova versão em rascunho" })
    .click();
  await expect(
    page.getByRole("heading", { name: "Versão 2 · DRAFT", exact: true }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Publicar versão 2", exact: true })
    .click();
  await page.getByRole("button", { name: "Confirmar", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Versão 2 · PUBLISHED", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Versão 1 · PUBLISHED", exact: true }),
  ).toBeVisible();
  await page.screenshot({
    path: `test-results-synthetic/backoffice-version-${test.info().project.name}.png`,
    fullPage: true,
  });
});
