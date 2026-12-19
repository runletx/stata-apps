// Graph Viewer: a graph drawn by Stata itself, shown exactly as Stata exported it. Not redrawn,
// no interaction with the marks. The SVG is shown through <img src="data:image/svg+xml;base64,..."> and never put
// into the DOM, so nothing inside it (labels typed by the user) can run. Zoom: fit width / 100 % / 200 % (CSS size),
// Ctrl/⌘ + wheel or pinch, drag to pan inside the scroll box; full screen through the host (MCP Apps) or the
// browser. When the host cannot show an SVG image, a 2000 px PNG from Stata is used instead.
import { useEffect, useRef, useState } from "react";
import { ChoicePills, IconButton, Segmented } from "../design";
import { useLang } from "../i18n";
import type { DisplayMode, HostInfo } from "../transport";
import { useK } from "./i18n";
import type { KitTransport } from "./transport";
import type { GraphSpec } from "./types";

type Zoom = "fit" | "100" | "200";

export function GraphView(p: { spec: GraphSpec; transport: KitTransport; sessionId: string | null; host: HostInfo | null;
  busy: boolean; onSwitch: (name: string) => void; onError: (e: unknown) => void }) {
  const K = useK();
  const lang = useLang();
  const [img, setImg] = useState<{ src: string; format: "svg" | "png" } | null>(null);
  const [loading, setLoading] = useState(false);
  const [zoom, setZoom] = useState<Zoom>("fit");
  const [scale, setScale] = useState(1);   // free zoom (wheel / pinch) relative to the natural size; 1 with the presets
  const [nat, setNat] = useState<{ w: number; h: number } | null>(null);
  const [graphs, setGraphs] = useState<string[]>(p.spec.graphs);
  const [display, setDisplay] = useState<DisplayMode>("inline");
  const box = useRef<HTMLDivElement>(null);
  const drag = useRef<{ x: number; y: number; l: number; t: number } | null>(null);

  const load = async (format: "svg" | "png") => {
    if (!p.spec.name) return;
    setLoading(true);
    try {
      const r = await p.transport.gvRender(p.sessionId, p.spec.name, format);
      setImg({ src: `data:${format === "svg" ? "image/svg+xml" : "image/png"};base64,${r.data_b64}`, format });
    } catch (e) {
      p.onError(e);
    } finally {
      setLoading(false);
    }
  };
  useEffect(() => { setImg(null); setNat(null); setZoom("fit"); setScale(1); setGraphs(p.spec.graphs); load("svg"); }, [p.spec.id]);
  useEffect(() => {  // the graph list may have grown since the tool call
    p.transport.gvList(p.sessionId).then((r) => setGraphs(r.graphs)).catch(() => {});
  }, [p.spec.id]);

  // natural size: Stata's SVG is 7.5 x 4.5 in by default; show 1 SVG inch as 96 px at 100 %
  const onLoad = (e: React.SyntheticEvent<HTMLImageElement>) => {
    const el = e.currentTarget;
    const w = el.naturalWidth || 720, h = el.naturalHeight || 432;
    setNat(img?.format === "png" ? { w: w / 2000 * 720, h: h / 2000 * 720 } : { w, h });
  };
  const width = zoom === "fit" ? undefined : (nat?.w ?? 720) * (zoom === "200" ? 2 : 1) * scale;

  const onWheel = (e: React.WheelEvent) => {
    if (!(e.ctrlKey || e.metaKey) || !nat) return;
    e.preventDefault();
    const cur = width ?? box.current?.clientWidth ?? nat.w;
    const next = Math.min(Math.max(cur * (e.deltaY < 0 ? 1.1 : 1 / 1.1), 120), nat.w * 6);
    setZoom("100");
    setScale(next / nat.w);
  };
  const down = (e: React.PointerEvent) => {
    if (zoom === "fit" || !box.current) return;
    drag.current = { x: e.clientX, y: e.clientY, l: box.current.scrollLeft, t: box.current.scrollTop };
    (e.target as Element).setPointerCapture?.(e.pointerId);
  };
  const move = (e: React.PointerEvent) => {
    const d = drag.current;
    if (!d || !box.current) return;
    box.current.scrollLeft = d.l - (e.clientX - d.x);
    box.current.scrollTop = d.t - (e.clientY - d.y);
  };
  const up = () => { drag.current = null; };

  const canHostFull = p.transport.kind === "mcp-apps" && !!p.host?.displayModes?.includes("fullscreen") && !!p.transport.requestDisplayMode;
  const canBrowserFull = p.transport.kind === "http" && typeof document !== "undefined" && !!document.fullscreenEnabled;
  const full = async () => {
    if (canHostFull) {
      setDisplay(await p.transport.requestDisplayMode!(display === "fullscreen" ? "inline" : "fullscreen"));
    } else if (canBrowserFull && box.current) {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await box.current.parentElement?.requestFullscreen();
    }
  };

  if (!p.spec.name) {
    return <div className="kit-empty gv-empty" data-testid="gv-none"><p>{K.gvNone}</p></div>;
  }
  return (
    <div className="gv" data-testid="gv">
      <div className="gv-bar">
        {graphs.length > 1 && (
          <div className="tk-field wide gv-pick"><span className="tk-label">{K.gvGraph}</span>
            <ChoicePills name="gv-switch" label={K.gvGraph} value={p.spec.name} testid="gv-switch" onChange={(v) => p.onSwitch(v)}
              options={graphs.map((g) => ({ value: g, label: g, disabled: p.busy }))} /></div>
        )}
        <Segmented name="gv-zoom" label={K.gvZoom} value={zoom} testid="gv-zoom" onChange={(z) => { setZoom(z); setScale(1); }}
          options={[{ value: "fit", label: K.gvFit, testid: "gv-fit" }, { value: "100", label: "100 %", testid: "gv-100" },
            { value: "200", label: "200 %", testid: "gv-200" }]} />
        {(canHostFull || canBrowserFull) && (
          <IconButton icon="expand" label={display === "fullscreen" ? K.gvExitFull : K.gvFull} onClick={full} testid="gv-full"
            pressed={display === "fullscreen"} />
        )}
      </div>
      <div ref={box} className={`gv-box ${zoom === "fit" ? "fit" : "zoomed"}`} data-testid="gv-box" onWheel={onWheel}
        onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up}>
        {img ? (
          <img src={img.src} alt={`${K.gvGraph} ${p.spec.name}`} data-testid="gv-img" data-format={img.format} draggable={false}
            style={width ? { width: `${Math.round(width)}px`, maxWidth: "none" } : undefined}
            onLoad={onLoad} onError={() => { if (img.format === "svg") load("png"); }} />
        ) : (
          <p className="hint gv-loading">{loading ? K.gvLoading : ""}</p>
        )}
      </div>
      {img?.format === "png" && <p className="hint" data-testid="gv-png">{K.gvPng}</p>}
      <p className="hint gv-asis" lang={lang === "zh" ? "zh-CN" : "en"}>{K.gvAsIs}</p>
    </div>
  );
}
