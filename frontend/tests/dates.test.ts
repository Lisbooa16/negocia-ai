import { expect, it } from "vitest";
import { dateOnly, dateTime } from "../src/shared/dates";
it("does not shift a contractual date across timezones", () =>
  expect(dateOnly("2027-01-01")).toBe("01/01/2027"));
it("preserves a leap day calendar date", () =>
  expect(dateOnly("2024-02-29")).toBe("29/02/2024"));
it("formats an absolute timestamp in the business timezone", () => {
  expect(dateTime("2026-12-15T12:00:00Z")).toContain("15/12/2026");
  expect(dateTime("2026-12-15T12:00:00Z")).toContain("09:00:00");
});
it("does not invent dates for invalid responses", () => {
  expect(dateOnly("invalid")).toBe("Data indisponível");
  expect(dateTime("invalid")).toBe("Data indisponível");
});
