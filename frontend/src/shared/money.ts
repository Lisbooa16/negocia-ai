/** Formatting only: preserves every decimal digit and never converts money to float. */
export function money(value: string, currency = "BRL"): string {
  if (!/^-?\d+(?:\.\d+)?$/.test(value)) throw new Error("Invalid decimal");
  const [whole, fraction = "00"] = value.split(".");
  return `${currency === "BRL" ? "R$" : currency} ${whole.replace(/\B(?=(\d{3})+(?!\d))/g, ".")},${fraction.padEnd(2, "0")}`;
}
