// Chart Kit legend: one key per overlaid model, drawn with the same line pattern and marker as the chart
// (so it reads in grayscale too), plus an optional right-aligned meta (e.g. "95% CI").
import { seriesStyle } from "./series";

export function LegendKey({ color, i }: { color: string; i: number }) {
  const st = seriesStyle(i);
  return (
    <svg width="26" height="12" aria-hidden="true" className="legend-key">
      <line x1="1" x2="25" y1="6" y2="6" stroke={color} strokeWidth={i === 0 ? 2 : 1.4} strokeDasharray={st.dash} />
      {st.symbol === "circle" ? <circle cx="13" cy="6" r="4" fill={color} />
        : st.symbol === "triangle" ? <path d="M13 2 L17 9.5 L9 9.5 Z" fill="var(--bg-raised)" stroke={color} strokeWidth="1.4" strokeLinejoin="round" />
        : <path d="M13 1.5 L17 6 L13 10.5 L9 6 Z" fill={color} />}
    </svg>
  );
}

export function ChartLegend({ items, meta, note, label = "Legend" }: { items: { name: string; color: string }[]; meta?: string; note?: string; label?: string }) {
  return (
    <div className="legend" aria-label={label}>
      {items.map((s, i) => (
        <span key={s.name} className={`legend-item${i ? " is-ref" : ""}`}><LegendKey color={s.color} i={i} />{s.name}</span>
      ))}
      {note && <span className="legend-note">{note}</span>}
      {meta && <span className="legend-meta num">{meta}</span>}
    </div>
  );
}
