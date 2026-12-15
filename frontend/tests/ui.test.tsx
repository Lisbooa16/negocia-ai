import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import { Confirm } from "../src/shared/Confirm";
import { Schedule } from "../src/features/consumer/Negotiation";
it("shows actual unequal payments and separates down payment", () => {
  render(
    <Schedule
      payments={[
        {
          kind: "DOWN_PAYMENT",
          index: null,
          amount: "10.00",
          due_date: "2027-01-01",
        },
        {
          kind: "INSTALLMENT",
          index: 1,
          amount: "15.01",
          due_date: "2027-02-01",
        },
        {
          kind: "INSTALLMENT",
          index: 2,
          amount: "15.02",
          due_date: "2027-03-01",
        },
      ]}
    />,
  );
  expect(screen.getByText("Entrada")).toBeVisible();
  expect(screen.getByText("R$ 15,01")).toBeVisible();
  expect(screen.getByText("R$ 15,02")).toBeVisible();
});
it("requires explicit confirmation and restores trigger focus", async () => {
  let count = 0;
  const user = userEvent.setup();
  render(
    <Confirm
      title="Publicar política"
      pending={false}
      onConfirm={() => count++}
    />,
  );
  const trigger = screen.getByRole("button", { name: "Publicar política" });
  await user.click(trigger);
  expect(screen.getByRole("dialog")).toBeVisible();
  expect(count).toBe(0);
  await user.click(screen.getByRole("button", { name: "Confirmar" }));
  expect(count).toBe(1);
  expect(trigger).toHaveFocus();
});
