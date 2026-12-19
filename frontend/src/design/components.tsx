// stata-apps Design System: small shared components (Preact via the react alias). Visual only: no app state.
// Stage C3 adds the Scientific Minimalism pieces: brand lockup, pills, metrics, choice pills (in-card radio
// groups instead of native dropdowns), the "…" menu, icon buttons, one-line notices.
import { useEffect, useRef, useState } from "react";
import { BrandMark, Icon, type IconName } from "./icons";

/** Brand lockup: mark + "stata-apps" + divider + app name (ref-1 top-left). */
export function BrandLockup({ app, size = 22 }: { app: string; size?: number }) {
  return (
    <span className="brand">
      <BrandMark size={size} />
      <span className="brand-name">stata-apps</span>
      <span className="brand-sep" aria-hidden="true" />
      <span className="brand-app">{app}</span>
    </span>
  );
}

/** Top bar (connection / loading states and the workbench): lockup, then the app's own content. */
export function AppHeader({ title, children }: { title: string; children?: any }) {
  return (
    <header className="topbar">
      <BrandLockup app={title} size={20} />
      {children}
    </header>
  );
}

/** Label + control row of a settings section (labels aligned in one column). */
export function Field(props: { label: string; htmlFor?: string; hint?: string; children: any; wide?: boolean }) {
  return (
    <div className={`field${props.wide ? " wide" : ""}`}>
      {props.htmlFor ? <label className="label" htmlFor={props.htmlFor} title={props.hint}>{props.label}</label>
        : <span className="label" title={props.hint}>{props.label}</span>}
      <div className="ctl">{props.children}</div>
    </div>
  );
}

/** One key number (ref-1 metric row): small label over a large bold value, optional quiet context. */
export function Metric({ label, value, testid, sub, secondary }: { label: string; value: any; testid?: string; sub?: any; secondary?: boolean }) {
  return (
    <div className={`metric${secondary ? " secondary" : ""}`}>
      <div className="metric-k" title={typeof label === "string" ? label : undefined}>{label}</div>
      <div className="metric-v-row">
        <span className="metric-v num" data-testid={testid}>{value}</span>
        {sub != null && <span className="metric-sub num">{sub}</span>}
      </div>
    </div>
  );
}
/** Back-compat alias (earlier name). */
export const Stat = ({ label, value, testid, secondary }: { label: string; value: number | string; testid?: string; secondary?: boolean }) =>
  <Metric label={label} value={value} testid={testid} secondary={secondary} />;

/** Integer with thousands separators drawn by CSS (the element's text stays the plain number, e.g. "3161",
 *  so copy / tests / screen readers get the exact value; the eye gets "3,161"). */
export function GroupedInt({ n }: { n: number | null | undefined }) {
  if (n == null || !Number.isFinite(n)) return <>—</>;
  const s = String(Math.trunc(Math.abs(n)));
  const head = s.length % 3 || 3;
  const parts = [s.slice(0, head)];
  for (let i = head; i < s.length; i += 3) parts.push(s.slice(i, i + 3));
  return <>{n < 0 ? "−" : ""}{parts[0]}{parts.slice(1).map((p, i) => <span key={i} className="th">{p}</span>)}</>;
}

/** Specification pill (ref-1): "Key: value ⌄". A button that opens the in-card settings. */
export function Pill(props: { k?: string; v: any; onClick?: () => void; icon?: IconName; chevron?: boolean; testid?: string;
  expanded?: boolean; title?: string; changed?: boolean; controls?: string }) {
  return (
    <button type="button" className={`pill${props.changed ? " is-changed" : ""}`} onClick={props.onClick} data-testid={props.testid}
      aria-expanded={props.expanded} aria-controls={props.controls} title={props.title}>
      {props.icon && <Icon name={props.icon} />}
      {props.k && <span className="pill-k">{props.k}</span>}
      <span className="pill-v">{props.v}</span>
      {props.chevron !== false && !props.icon && <Icon name="chevronDown" size={14} />}
    </button>
  );
}

export interface SegOption<T extends string | number> { value: T; label: string; testid?: string; disabled?: boolean; title?: string;
  /** colour preview: small swatches drawn before the label (series colour choice) */
  swatch?: string[] }
/** Segmented control (radio group underneath: arrow keys move the selection). Numbers work too (confidence level). */
export function Segmented<T extends string | number>(props: { name: string; label: string; value: T; options: SegOption<T>[];
  onChange: (v: T) => void; block?: boolean; testid?: string }) {
  return (
    <div className={`seg${props.block ? " block" : ""}`} role="radiogroup" aria-label={props.label} data-testid={props.testid}>
      {props.options.map((o) => (
        <label key={String(o.value)} className="seg-item" title={o.title}>
          <input type="radio" name={props.name} data-testid={o.testid} checked={props.value === o.value} disabled={o.disabled}
            onChange={() => props.onChange(o.value)} />
          <span>{o.swatch && <Swatch colors={o.swatch} />}{o.label}</span>
        </label>
      ))}
    </div>
  );
}

/** Colour preview: one to three small squares (decorative; the option's text names the colour). */
export function Swatch({ colors }: { colors: string[] }) {
  return (
    <i className="swatch" aria-hidden="true">
      {colors.map((c, i) => <b key={i} style={{ background: c }} />)}
    </i>
  );
}

/** Choice pills: a wrapping radio group drawn as small pills. Replaces native dropdowns inside chat cards
 *  (an MCP Apps iframe can clip a dropdown's popup); arrow keys and screen readers work as for radios. */
export function ChoicePills<T extends string | number>(props: { name: string; label: string; value: T;
  options: { value: T; label: string; disabled?: boolean; title?: string; swatch?: string[] }[]; onChange: (v: T) => void; testid?: string }) {
  return (
    <div className="choice" role="radiogroup" aria-label={props.label} data-testid={props.testid}>
      {props.options.map((o) => (
        <label key={String(o.value)} className="choice-item" title={o.title}>
          <input type="radio" name={props.name} data-testid={props.testid ? `${props.testid}-${o.value}` : undefined}
            checked={props.value === o.value} disabled={o.disabled} onChange={() => props.onChange(o.value)} />
          <span className="num">{o.swatch && <Swatch colors={o.swatch} />}{o.label}</span>
        </label>
      ))}
    </div>
  );
}

/** Multi-select choice pills: the same pills as `ChoicePills` (font, radius, selected state), with checkboxes
 *  underneath; the selected pills are the "chosen" tags. */
export function MultiPills(props: { label: string; value: string[]; testid?: string; itemTestid?: (v: string) => string;
  options: { value: string; label: string; disabled?: boolean; title?: string }[]; onToggle: (v: string, on: boolean) => void }) {
  return (
    <div className="choice" role="group" aria-label={props.label} data-testid={props.testid}>
      {props.options.map((o) => {
        const on = props.value.includes(o.value);
        return (
          <label key={o.value} className="choice-item" title={o.title}>
            <input type="checkbox" data-testid={props.itemTestid?.(o.value)} checked={on} disabled={o.disabled}
              onChange={() => props.onToggle(o.value, !on)} />
            <span className="num">{o.label}</span>
          </label>
        );
      })}
    </div>
  );
}

/** On / off switch (a checkbox underneath). */
export function Switch(props: { checked: boolean; onChange: (v: boolean) => void; label: string; testid?: string; disabled?: boolean }) {
  return (
    <label className="check">
      <input type="checkbox" role="switch" className="switch" data-testid={props.testid} checked={props.checked} disabled={props.disabled}
        aria-checked={props.checked} onChange={(e) => props.onChange((e.currentTarget as HTMLInputElement).checked)} />
      <span>{props.label}</span>
    </label>
  );
}

/** Square icon-only button with an accessible name (header: theme, "…"). */
export function IconButton(props: { icon: IconName; label: string; onClick: () => void; testid?: string; expanded?: boolean;
  pressed?: boolean; disabled?: boolean }) {
  return (
    <button type="button" className="icon-btn" aria-label={props.label} title={props.label} onClick={props.onClick} data-testid={props.testid}
      aria-expanded={props.expanded} aria-pressed={props.pressed} disabled={props.disabled}>
      <Icon name={props.icon} />
    </button>
  );
}

/** Popover state shared by the menus: closes on Escape / outside click. */
function usePopover() {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const down = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false); };
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", down);
    document.addEventListener("keydown", key);
    return () => { document.removeEventListener("mousedown", down); document.removeEventListener("keydown", key); };
  }, [open]);
  return { open, setOpen, ref };
}

/** "…" menu: an icon button and a small popover list inside the card (closes on Escape / outside click). */
export function Menu(props: { label: string; testid?: string; items: ({ label: string; icon?: IconName; onClick: () => void;
  testid?: string; disabled?: boolean; title?: string; checked?: boolean } | null)[] }) {
  const { open, setOpen, ref } = usePopover();
  return (
    <div className="menu-wrap" ref={ref}>
      <IconButton icon="more" label={props.label} testid={props.testid} expanded={open} onClick={() => setOpen(!open)} />
      {open && (
        <div className="menu" role="menu" aria-label={props.label}>
          {props.items.filter(Boolean).map((it) => (
            <button key={it!.label} type="button" role="menuitem" className="menu-item" data-testid={it!.testid} disabled={it!.disabled}
              title={it!.title} aria-checked={it!.checked} onClick={() => { setOpen(false); it!.onClick(); }}>
              {it!.icon && <Icon name={it!.icon} />}<span>{it!.label}</span>
              {it!.checked && <span className="menu-check" aria-hidden="true">✓</span>}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

/** Single-choice menu behind a compact header button (icon + short value), e.g. the language switch
 *  (Auto / English / 简体中文). Items are menuitemradio; the popover stays inside the card. */
export function ChoiceMenu<T extends string>(props: { label: string; icon: IconName; short: string; value: T; testid?: string;
  options: { value: T; label: string; hint?: string; lang?: string }[]; onChange: (v: T) => void }) {
  const { open, setOpen, ref } = usePopover();
  return (
    <div className="menu-wrap" ref={ref}>
      <button type="button" className="icon-btn choice-btn" aria-label={`${props.label}: ${props.short}`} title={props.label}
        aria-haspopup="menu" aria-expanded={open} data-testid={props.testid} onClick={() => setOpen(!open)}>
        <Icon name={props.icon} /><span className="choice-short">{props.short}</span>
      </button>
      {open && (
        <div className="menu menu-narrow" role="menu" aria-label={props.label}>
          {props.options.map((o) => (
            <button key={o.value} type="button" role="menuitemradio" className="menu-item" aria-checked={o.value === props.value}
              data-testid={props.testid ? `${props.testid}-${o.value}` : undefined} lang={o.lang}
              onClick={() => { setOpen(false); props.onChange(o.value); }}>
              <span className="menu-text"><span>{o.label}</span>{o.hint && <span className="menu-hint">{o.hint}</span>}</span>
              {o.value === props.value && <span className="menu-check" aria-hidden="true">✓</span>}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

/** Grouped actions (one bar: pin, export, copy, save...). */
export function Toolbar({ label, children }: { label: string; children: any }) {
  return <div className="toolbar" role="toolbar" aria-label={label}>{children}</div>;
}

export function ToolButton(props: { icon: IconName; label: string; onClick: () => void; disabled?: boolean; title?: string;
  testid?: string; expanded?: boolean; pressed?: boolean; controls?: string; variant?: "primary" | "secondary" }) {
  return (
    <button type="button" className={`tool${props.variant ? ` btn ${props.variant}` : ""}`} data-testid={props.testid} onClick={props.onClick}
      disabled={props.disabled} title={props.title} aria-expanded={props.expanded} aria-pressed={props.pressed} aria-controls={props.controls}>
      <Icon name={props.icon} />
      <span>{props.label}</span>
    </button>
  );
}

export const ToolSep = () => <span className="tool-sep" aria-hidden="true" />;

/** Status glyph for notices: error (circle !), caution (triangle !), info (circle i). */
export function StatusIcon({ sev }: { sev: "error" | "caution" | "info" }) {
  return (
    <svg className="icon" width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
      {sev === "caution"
        ? <path d="M8 1.8 15 14H1L8 1.8Z" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinejoin="round" />
        : <circle cx="8" cy="8" r="6.3" fill="none" stroke="currentColor" strokeWidth="1.4" />}
      {sev === "info"
        ? <path d="M8 7.2v4.3M8 4.6v.1" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
        : <path d={sev === "caution" ? "M8 6.2v3.6M8 11.9v.1" : "M8 4.6v4.2M8 11.2v.1"} stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />}
    </svg>
  );
}
