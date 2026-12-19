import { describe, expect, it } from "vitest";
import { cleanName, isConflict, joinPath, looksAbsolute, nameProblem, shortDir, snapshotName } from "./exportPath";

describe("export dialog: file name", () => {
  it("accepts ordinary names, including Chinese", () => {
    expect(nameProblem("event_study_lnwage")).toBeNull();
    expect(nameProblem("事件研究 图1")).toBeNull();
  });
  it("refuses what Windows or Stata cannot take", () => {
    expect(nameProblem("")).toBe("empty");
    expect(nameProblem("   ")).toBe("empty");
    for (const c of ["a/b", "a\\b", "a:b", "a*b", "a?b", 'a"b', "a<b", "a>b", "a|b", "a`b", "a$b"]) expect(nameProblem(c), c).toBe("chars");
    expect(nameProblem("CON")).toBe("reserved");
    expect(nameProblem("lpt1")).toBe("reserved");
    expect(nameProblem("name.")).toBe("dot");
    expect(nameProblem("x".repeat(121))).toBe("long");
  });
  it("cleans suggested names", () => {
    expect(cleanName("event_study_ln:wage$")).toBe("event_study_ln_wage_");
  });
});

describe("export dialog: paths", () => {
  it("joins folder, name and extension once", () => {
    expect(joinPath("E:\\Projects\\Documents\\Research", "es", ".do")).toBe("E:\\Projects\\Documents\\Research\\es.do");
    expect(joinPath("C:\\Research\\", "es.do", ".do")).toBe("C:\\Research\\es.do");
    expect(joinPath("C:", "es", ".svg")).toBe("C:\\es.svg");
    expect(joinPath("C:\\", "es", ".png")).toBe("C:\\es.png");
    expect(joinPath("/home/me/out", " es ", ".pdf")).toBe("/home/me/out/es.pdf");
    expect(joinPath("D:/data/out", "fig", ".PNG")).toBe("D:/data/out/fig.PNG");
  });
  it("shows the last two folder levels", () => {
    expect(shortDir("E:\\Projects\\Documents\\Research")).toBe("Documents / Research");
    expect(shortDir("C:\\Research\\")).toBe("C: / Research");
    expect(shortDir("/home/me")).toBe("home / me");
    expect(shortDir(null)).toBe("");
  });
  it("recognises absolute folders", () => {
    expect(looksAbsolute("C:\\x")).toBe(true);
    expect(looksAbsolute("\\\\server\\share\\x")).toBe(true);
    expect(looksAbsolute("/tmp")).toBe(true);
    expect(looksAbsolute("x\\y")).toBe(false);
    expect(looksAbsolute("C:x")).toBe(false);
  });
  it("names the snapshot after the do-file and maps the backend refusal to a conflict", () => {
    expect(snapshotName("event_study_y")).toBe("event_study_y_data.dta");
    expect(snapshotName("a.do")).toBe("a_data.dta");
    expect(isConflict("export failed: C:\\x\\a.do already exists (set overwrite to replace it)")).toBe(true);
    expect(isConflict("export failed: folder does not exist")).toBe(false);
  });
});
