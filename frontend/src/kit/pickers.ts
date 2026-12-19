// Variable pickers of the Kit panel (Chart Kit and Table Kit). //  - the button order is fixed (the order of the variables in the data); choosing one only moves the highlight,
//    it never moves the button to the front (that looked like "the choice was reset");
//  - value pickers list measured (continuous) variables; ID / time variables and group codes are left out (a mean
//    of `firm` or `year` means nothing), group pickers list the group codes;
//  - one variable cannot be both the value and the group (or x and y): the conflicting button is disabled.
import type { VarInfo } from "./transport";

export type VarRole = "continuous" | "category" | "id" | "time" | "string" | "other";

/** Role of a variable (from kit_vars; older servers / the Mock recordings have no `role`: value label = group). */
export function roleOf(v: VarInfo): VarRole {
  if (v.is_string) return "string";
  if (v.role) return v.role;
  return v.value_label ? "category" : "continuous";
}

/** Names in data order, filtered by role (and, for group pickers, by the number of groups the chart can draw),
 *  at most `max`; a current choice outside that list is added at the END (never at the front), so the other
 *  buttons keep their places. */
export function stableChoices(vars: VarInfo[] | null, current: (string | null | undefined)[], roles: VarRole[], max = 10,
  maxLevels?: number): string[] {
  const out = (vars ?? []).filter((v) => !v.name.startsWith("_") && roles.includes(roleOf(v))
    && (maxLevels == null || v.levels == null || v.levels <= maxLevels)).map((v) => v.name).slice(0, max);
  for (const c of current) if (c && !out.includes(c)) out.push(c);
  return out;
}

export const VALUE_ROLES: VarRole[] = ["continuous"];
export const X_ROLES: VarRole[] = ["continuous", "time"];
export const GROUP_ROLES: VarRole[] = ["category"];

/** Most groups a chart kind can draw (the backend limits in kit/chart_guard.py): a group variable with more distinct
 *  values is not offered (no "panels by bt" with 8 panels of 2 points). */
export const MAX_GROUPS_FOR: Record<string, number> = {
  line: 4, scatter: 4, density: 4, point_interval: 4, band: 4, area: 4, step: 4,   // overlaid series: four styles
  bar: 20, box: 20, pie: 12, facet: 9, summary: 40,
};
