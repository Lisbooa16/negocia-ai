import { act, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useExpired } from "../src/shared/useExpired";
afterEach(() => vi.useRealTimers());
it("hides a code at its deadline without waiting for another API response", () => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-12-15T12:00:00Z"));
  const hook = renderHook(() => useExpired("2026-12-15T12:00:01Z"));
  expect(hook.result.current).toBe(false);
  act(() => vi.advanceTimersByTime(1002));
  expect(hook.result.current).toBe(true);
});
it.each([undefined, "invalid", "2000-01-01T00:00:00Z"])(
  "fails closed for %s",
  (value) => {
    const hook = renderHook(() => useExpired(value));
    expect(hook.result.current).toBe(true);
  },
);
it("cancels the display timer when leaving the screen", () => {
  vi.useFakeTimers();
  const hook = renderHook(() =>
    useExpired(new Date(Date.now() + 10000).toISOString()),
  );
  expect(vi.getTimerCount()).toBe(1);
  hook.unmount();
  expect(vi.getTimerCount()).toBe(0);
});
