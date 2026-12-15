import { describe, expect, it } from "vitest";
import { money } from "../src/shared/money";
describe("exact monetary presentation", () => {
  it("keeps currencies explicit without conversion", () =>
    expect(money("1.00", "USD")).toBe("USD 1,00"));
  it.each([
    ["1.25998", "R$ 1,25998"],
    ["1.26", "R$ 1,26"],
    ["-0.00002", "R$ -0,00002"],
    ["9999999999999999.99", "R$ 9.999.999.999.999.999,99"],
    ["0", "R$ 0,00"],
    ["1.000", "R$ 1,000"],
  ])("preserves %s", (value, result) => expect(money(value)).toBe(result));
  it.each(["NaN", "Infinity", "1e10", "<script>", "1,20"])(
    "rejects %s",
    (value) => expect(() => money(value)).toThrow(),
  );
});
