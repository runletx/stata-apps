// fixed button order, value pickers without ID / group variables.
import { describe, expect, it } from "vitest";
import { roleOf, stableChoices, GROUP_ROLES, MAX_GROUPS_FOR, VALUE_ROLES, X_ROLES } from "./pickers";
import type { VarInfo } from "./transport";

const v = (name: string, role?: VarInfo["role"], extra: Partial<VarInfo> = {}): VarInfo =>
  ({ name, label: "", is_string: false, value_label: null, role, ...extra });
const VARS = [v("firm", "id"), v("year", "time"), v("industry", "category"), v("soe", "category"), v("resilience", "continuous"),
  v("slack", "continuous"), v("size", "continuous"), v("lev", "continuous"), v("name", undefined, { is_string: true }), v("_est_m1", "category")];

describe("Kit variable pickers", () => {
  it("keeps the data order whatever is chosen (choosing never moves a button to the front)", () => {
    const a = stableChoices(VARS, ["resilience"], VALUE_ROLES);
    const b = stableChoices(VARS, ["size"], VALUE_ROLES);
    const c = stableChoices(VARS, ["lev"], VALUE_ROLES);
    expect(a).toEqual(["resilience", "slack", "size", "lev"]);
    expect(b).toEqual(a);
    expect(c).toEqual(a);
  });
  it("value pickers leave out ID, time and group variables; group pickers list group codes", () => {
    const vals = stableChoices(VARS, [], VALUE_ROLES);
    for (const n of ["firm", "year", "industry", "soe", "name", "_est_m1"]) expect(vals).not.toContain(n);
    expect(stableChoices(VARS, [], GROUP_ROLES)).toEqual(["industry", "soe"]);
    expect(stableChoices(VARS, [], X_ROLES)).toEqual(["year", "resilience", "slack", "size", "lev"]);
  });
  it("a current choice outside the list is added at the end, not the front", () => {
    expect(stableChoices(VARS, ["soe"], VALUE_ROLES)).toEqual(["resilience", "slack", "size", "lev", "soe"]);
    expect(stableChoices(VARS, ["size"], VALUE_ROLES, 2)).toEqual(["resilience", "slack", "size"]);
  });
  it("older servers (no role): a value label means a group, strings are strings", () => {
    expect(roleOf(v("x"))).toBe("continuous");
    expect(roleOf(v("g", undefined, { value_label: "gl" }))).toBe("category");
    expect(roleOf(v("s", undefined, { is_string: true }))).toBe("string");
  });
  // the panel / group / slice pickers offered bt, tie and event
  it("group pickers leave out codes on few rows (role other) and variables with more groups than the kind can draw", () => {
    const B = [...VARS, v("region", "category", { levels: 3 }), v("bt", "other", { levels: 8 }), v("tie", "other", { levels: 4 }),
      v("event", "other", { levels: 2 }), v("bg", "other", { levels: 2, value_label: "ck_bg" }), v("dur", "continuous")];
    B.find((x) => x.name === "industry")!.levels = 8;
    B.find((x) => x.name === "soe")!.levels = 2;
    const all = stableChoices(B, [], GROUP_ROLES);
    for (const n of ["bt", "tie", "event", "bg", "dur"]) expect(all).not.toContain(n);
    expect(all).toEqual(["industry", "soe", "region"]);
    expect(stableChoices(B, [], GROUP_ROLES, 10, MAX_GROUPS_FOR.facet)).toEqual(["industry", "soe", "region"]);   // 8 <= 9 panels
    expect(stableChoices(B, [], GROUP_ROLES, 10, MAX_GROUPS_FOR.scatter)).toEqual(["soe", "region"]);            // 4 overlaid series
    expect(stableChoices(B, [], GROUP_ROLES, 10, MAX_GROUPS_FOR.pie)).toEqual(["industry", "soe", "region"]);
    for (const n of ["bt", "tie", "event"]) expect(stableChoices(B, [], VALUE_ROLES)).not.toContain(n);
    // the band demo's own group (bg, on 16 rows) still shows when it is the current choice: at the end
    expect(stableChoices(B, ["bg"], GROUP_ROLES, 10, MAX_GROUPS_FOR.band)).toEqual(["soe", "region", "bg"]);
  });
});
