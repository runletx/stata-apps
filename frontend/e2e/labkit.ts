// Shared helpers for the browser-mode specs (the page itself is the panel, no host iframe).
import { expect, type Frame } from "@playwright/test";

export const lab = (f: Frame) => f.evaluate(() => {
  const l = (window as any).__esLab;
  return { accepted: l.accepted, outcomes: l.outcomes, calls: { ...l.calls }, shown: l.shown, points: l.points,
           pending: l.pending, ctx: l.ctx, restored: l.restored, spec: l.spec, cfg: l.cfg };
});

/** Wait until the panel shows an accepted result for exactly these controls and nothing is pending. */
export async function settled(f: Frame, controls: string[], minAccepted = 1) {
  await expect.poll(async () => {
    try {
      const s = await lab(f);
      return !!s.shown && s.pending == null && s.accepted.length >= minAccepted &&
        JSON.stringify([...s.shown.spec.controls].sort()) === JSON.stringify([...controls].sort());
    } catch {
      return false;
    }
  }, { timeout: 180_000, intervals: [300] }).toBe(true);
  return lab(f);
}

export function close(a: number | null, b: number | null, tol = 1e-10) {
  if (a == null || b == null) return a === b;
  return Math.abs(a - b) <= tol * Math.max(1, Math.abs(b));
}
