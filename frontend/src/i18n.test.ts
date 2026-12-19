import { describe, expect, it } from "vitest";
import { langOf, pick, resolveLang, STRINGS } from "./i18n";

describe("interface copy", () => {
  it("English and Chinese have the same keys", () => {
    expect(Object.keys(STRINGS.zh).sort()).toEqual(Object.keys(STRINGS.en).sort());
  });
  it("follows the locale: zh-* is Chinese, anything else English", () => {
    expect(langOf("zh-CN")).toBe("zh");
    expect(langOf("zh-Hant-TW")).toBe("zh");
    expect(langOf("en-US")).toBe("en");
    expect(langOf("de")).toBe("en");
    expect(langOf(undefined)).toBe("en");
  });
  it("manual choice wins over host and browser; Auto follows the host, then the browser (C3.1)", () => {
    expect(resolveLang("zh", "en-US", "en-US")).toBe("zh");
    expect(resolveLang("en", "zh-CN", "zh-CN")).toBe("en");
    expect(resolveLang("auto", "zh-CN", "en-US")).toBe("zh");
    expect(resolveLang("auto", null, "zh-CN")).toBe("zh");
    // a host locale that is not Chinese (e.g. Claude Desktop's "ko-KR") gives English in Auto mode
    expect(resolveLang("auto", "ko-KR", "zh-CN")).toBe("en");
  });
  it("backend bilingual text in the same language", () => {
    expect(pick({ en: "a", zh: "甲" }, "zh")).toBe("甲");
    expect(pick({ en: "a", zh: "甲" }, "en")).toBe("a");
    expect(pick({ en: "", zh: "甲" }, "en")).toBe("甲");
  });
  it("never says the pre-trend test passed", () => {
    for (const d of Object.values(STRINGS)) expect(JSON.stringify(d)).not.toMatch(/passed|通过检验/i);
  });
});
