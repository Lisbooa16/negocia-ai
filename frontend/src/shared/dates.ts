/** Contractual dates are calendar strings, not UTC instants. */
export function dateOnly(iso: string) {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
  return match ? `${match[3]}/${match[2]}/${match[1]}` : "Data indisponível";
}
export function dateTime(iso: string, timeZone = "America/Sao_Paulo") {
  const instant = new Date(iso);
  return Number.isFinite(instant.getTime())
    ? new Intl.DateTimeFormat("pt-BR", {
        dateStyle: "short",
        timeStyle: "medium",
        timeZone,
      }).format(instant)
    : "Data indisponível";
}
