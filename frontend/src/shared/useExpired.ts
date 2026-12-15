import { useEffect, useState } from "react";
/** Conservative display cutoff only. The server remains the authority for usability. */
export function useExpired(expiresAt: string | undefined) {
  const [, refresh] = useState(0);
  useEffect(() => {
    if (!expiresAt) return;
    const remaining = Date.parse(expiresAt) - Date.now();
    if (remaining <= 0 || !Number.isFinite(remaining)) return;
    const timer = window.setTimeout(
      () => refresh((value) => value + 1),
      Math.min(remaining + 1, 2147483647),
    );
    return () => window.clearTimeout(timer);
  }, [expiresAt]);
  return (
    !expiresAt ||
    !Number.isFinite(Date.parse(expiresAt)) ||
    Date.parse(expiresAt) <= Date.now()
  );
}
