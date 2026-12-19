import { describe, expect, it } from "vitest";
import type { PlotPoint } from "./Chart";
import { buildFigureSvg, niceTicks, pngInfo, pngWithDpi } from "./figure";

function pts(omit: number[] = [], lead = -3, lag = 3, base = -1, bin = true): PlotPoint[] {
  const out: PlotPoint[] = [];
  for (let k = lead; k <= lag; k++) {
    const binnedLabel = bin && k === lead ? `≤−${-k}` : bin && k === lag ? `≥${k}` : undefined;
    if (k === base) out.push({ rel_time: k, coef: 0, lo: null, hi: null, isBase: true, omitted: false });
    else if (omit.includes(k)) out.push({ rel_time: k, coef: null, lo: null, hi: null, isBase: false, omitted: true, binnedLabel });
    else out.push({ rel_time: k, coef: 0.2 * k, lo: 0.2 * k - 0.1, hi: 0.2 * k + 0.1, isBase: false, omitted: false, binnedLabel });
  }
  return out;
}

const markers = (svg: string) => [...svg.matchAll(/data-k="(-?\d+)" data-base="(\d)"[^>]*?(?:cy="([-\d.]+)"|d="M[-\d.]+ ([-\d.]+))/g)]
  .map((m) => ({ k: Number(m[1]), base: m[2] === "1" }));

describe("publication figure (SVG)", () => {
  it("title is an export option: off by default, \"Figure 1. …\" when asked", () => {
    const off = buildFigureSvg([{ label: "Current", points: pts() }], { size: "single", lang: "en", level: 95, range: [-3, 3] });
    expect(off.svg).not.toContain('data-role="title"');
    const on = buildFigureSvg([{ label: "Current", points: pts() }], { size: "double", lang: "en", level: 95, range: [-3, 3], title: true });
    expect(on.svg).toContain('data-role="title"');
    expect(on.svg).toContain("Figure 1. Dynamic treatment effects (event-study estimates)");
    expect(on.svg).not.toMatch(/<title/);
    // notes stay with or without the title
    expect(on.svg).toContain("Hollow marker: base period");
  });

  it("omitted periods are not drawn (no marker, no CI, line broken) and are listed in the note", () => {
    const f = buildFigureSvg([{ label: "Current", points: pts([1]) }], { size: "single", lang: "en", level: 95, range: [-3, 3] });
    const ks = markers(f.svg).map((m) => m.k);
    expect(ks).not.toContain(1);
    expect(ks).toContain(-1);
    expect(f.svg).not.toContain('data-ci="1"');
    // the connecting line has two pieces (broken at 1)
    expect(f.svg.match(/<polyline/g)?.length).toBe(2);
    expect(f.svg).toContain("Not estimable, not plotted: t = 1.");
  });

  it("base period is hollow and named in the note; endpoints ≤−k / ≥k; onset and zero lines; no title", () => {
    const f = buildFigureSvg([{ label: "Current", points: pts() }], { size: "single", lang: "en", level: 95, range: [-3, 3] });
    expect(f.svg).toMatch(/data-k="-1" data-base="1"[^>]*fill="#ffffff"/);
    expect(f.svg).toContain("Hollow marker: base period (t = −1), normalized to 0.");
    expect(f.svg).toContain(">≤−3</text>");
    expect(f.svg).toContain(">≥3</text>");
    expect(f.svg).toContain('data-role="onset"');
    expect(f.svg).toContain('data-role="zero"');
    expect(f.svg).toContain("Periods relative to treatment");
    expect(f.svg).toContain("Coefficient and 95% CI");
    expect(f.svg).not.toMatch(/<title/);
    expect(f.svg).toContain('<rect width="100%" height="100%" fill="#ffffff"/>');
  });

  it("sizes: single column 3.5 in, double column 7 in, with larger fonts", () => {
    const s = buildFigureSvg([{ label: "a", points: pts() }], { size: "single", lang: "en", level: 95, range: [-3, 3] });
    const d = buildFigureSvg([{ label: "a", points: pts() }], { size: "double", lang: "en", level: 95, range: [-3, 3] });
    expect(s.svg).toMatch(/width="3.5in" height="2.5in" viewBox="0 0 252 180"/);
    expect(d.svg).toMatch(/width="7in" height="3.6in" viewBox="0 0 504 259.2"/);
    expect(s.svg).toContain('font-size="8"');
    expect(d.svg).toContain('font-size="9"');
  });

  it("overlay: told apart by line pattern and marker shape, legend shown; grayscale only", () => {
    const f = buildFigureSvg([{ label: "Current", points: pts() }, { label: "Baseline", points: pts() }],
      { size: "single", lang: "en", level: 90, range: [-3, 3] });
    expect(f.svg).toContain('stroke-dasharray="3.2 2"');
    expect(f.svg).toMatch(/<g data-series="2">[\s\S]*<path data-k=/);  // triangles for the baseline
    expect(f.svg).toMatch(/<g data-series="1">[\s\S]*<circle data-k=/);
    expect(f.svg).toContain(">Baseline</text>");
    expect(f.svg).toContain("Hollow markers:");
    const colours = new Set([...f.svg.matchAll(/(?:stroke|fill)="(#[0-9a-f]{6})"/g)].map((m) => m[1]));
    for (const c of colours) expect(c.slice(1, 3) === c.slice(3, 5) && c.slice(3, 5) === c.slice(5, 7), c).toBe(true);
  });

  it("a narrower plot range drops the binned endpoint labels and the onset line when 0/−1 are outside", () => {
    const f = buildFigureSvg([{ label: "a", points: pts() }], { size: "single", lang: "zh", level: 95, range: [1, 3] });
    expect(f.svg).not.toContain("≤");
    expect(f.svg).not.toContain('data-role="onset"');
    expect(f.svg).toContain("相对处理时间");
  });

  it("nice ticks", () => {
    expect(niceTicks(-0.43, 1.32)).toEqual({ ticks: [-0.5, 0, 0.5, 1, 1.5], decimals: 1 });
    expect(niceTicks(0, 0.07).decimals).toBe(2);
  });
});

describe("PNG dpi", () => {
  // a minimal valid 1x1 PNG built here (signature, IHDR, IDAT, IEND)
  function tinyPng(): Uint8Array {
    const crcT = (b: Uint8Array) => {
      let c = 0xffffffff;
      for (const x of b) {
        c ^= x;
        for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
      }
      return (c ^ 0xffffffff) >>> 0;
    };
    const chunk = (type: string, body: Uint8Array) => {
      const t = new Uint8Array([...type].map((c) => c.charCodeAt(0)));
      const out = new Uint8Array(12 + body.length);
      const dv = new DataView(out.buffer);
      dv.setUint32(0, body.length);
      out.set(t, 4);
      out.set(body, 8);
      dv.setUint32(8 + body.length, crcT(new Uint8Array([...t, ...body])));
      return out;
    };
    const ihdr = new Uint8Array(13);
    new DataView(ihdr.buffer).setUint32(0, 1050);
    new DataView(ihdr.buffer).setUint32(4, 750);
    ihdr.set([8, 2, 0, 0, 0], 8);
    const idat = new Uint8Array([0x78, 0x9c, 0x63, 0x00, 0x00, 0x00, 0x01, 0x00, 0x01]); // zlib of one 0 byte
    const parts = [new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10]), chunk("IHDR", ihdr), chunk("IDAT", idat), chunk("IEND", new Uint8Array())];
    return new Uint8Array(parts.flatMap((p) => [...p]));
  }

  it("adds a pHYs chunk with the requested dpi right after IHDR (valid CRC), replacing an old one", () => {
    const p = pngWithDpi(tinyPng(), 300);
    expect(pngInfo(p)).toEqual({ width: 1050, height: 750, dpi: 300 });
    expect(String.fromCharCode(...p.slice(37, 41))).toBe("pHYs");
    const again = pngWithDpi(p, 600);
    expect(pngInfo(again).dpi).toBe(600);
    expect(again.length).toBe(p.length);
  });
});
