import { expect, test } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
test("public navigation and responsive layout", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toContainText(
    "Um novo caminho",
  );
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBeTruthy();
  await expect(
    page.getByRole("link", { name: "Portal do consumidor" }),
  ).toBeVisible();
  await page.keyboard.press("Tab");
  await expect(
    page.getByRole("link", { name: "Ir ao conteúdo" }),
  ).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(
    page.getByRole("link", { name: "Portal do consumidor" }),
  ).toBeFocused();
  const accessibility = await new AxeBuilder({ page }).analyze();
  expect(accessibility.violations).toEqual([]);
  await page.screenshot({
    path: `test-results/home-${test.info().project.name}.png`,
    fullPage: true,
  });
});
test("consumer gate stays closed with real backend", async ({ page }) => {
  await page.goto("/consumer");
  await expect(page.getByRole("alert")).toContainText("indisponível");
  const response = await page.request.get("/api/v1/consumer/debts/");
  expect(response.status()).toBe(503);
  expect(
    await page.evaluate(() => localStorage.length + sessionStorage.length),
  ).toBe(0);
});
test("staff login is accessible without financial content", async ({
  page,
}) => {
  await page.goto("/backoffice");
  await expect(
    page.getByRole("heading", { name: "Bem-vindo ao backoffice" }),
  ).toBeVisible();
  await expect(page.getByLabel("Usuário", { exact: true })).toBeVisible();
  await expect(page.getByLabel("Senha")).toHaveAttribute("type", "password");
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  await page.screenshot({
    path: `test-results/login-${test.info().project.name}.png`,
    fullPage: true,
  });
});
