// stata-apps visual language: the brand mark (same drawing as docs/brand/stata-apps-mark-16.svg) and a small
// set of 16 px stroke icons (1.5 px, round caps, currentColor). Decorative: always aria-hidden.

/** Brand mark, 16-grid version (legible from 16 to 24 px). */
export function BrandMark({ size = 18 }: { size?: number }) {
  return (
    <svg className="brand-mark" width={size} height={size} viewBox="0 0 16 16" aria-hidden="true">
      <rect width="16" height="16" rx="3.75" fill="var(--brand)" />
      <path d="M2.5 11.5H13.5" fill="none" stroke="#fff" strokeOpacity=".5" strokeWidth="1.25" strokeLinecap="round" />
      <path d="M8 6.2V9.6M11.75 3V7.6" fill="none" stroke="#fff" strokeWidth="1.5" strokeLinecap="round" />
      <circle cx="4.25" cy="11.5" r="1.55" fill="#fff" />
      <circle cx="8" cy="8" r="1.6" fill="#fff" />
      <circle cx="11.75" cy="5.4" r="1.6" fill="#fff" />
    </svg>
  );
}

const PATHS = {
  pin: "M6 2.5h4M8 2.5v4M5 6.5h6l-.8 3.5H5.8L5 6.5ZM8 10v3.5",
  folder: "M2.5 4.5v8h11v-6.5H7.5L6 4.5Z",
  check: "M3.5 8.3l3 3 6-6.6",
  figure: "M2.5 13.5h11M3.5 2.5v11M6.5 10.5V7M9.5 8V4.5M12.5 6.5V3.5M5.5 10.5h2M8.5 8h2M5.5 7h2M8.5 4.5h2",
  copy: "M5.5 5.5h7v8h-7zM3.5 10.5v-8h7",
  save: "M8 2.5v7.5M5 7.5l3 3 3-3M3 12v1.5h10V12",
  chevron: "M6 4l4 4-4 4",
  info: "M8 7.3v4M8 5v.01",
  close: "M4.5 4.5l7 7M11.5 4.5l-7 7",
  unpin: "M4 4l8 8M6 2.5h4M8 2.5v4M11 6.5l-.8 3.5H5.8L5 6.5M8 10v3.5",
  sliders: "M2.5 4.5h6M11.5 4.5h2M2.5 11.5h2M7.5 11.5h6M8.5 3v3M4.5 10v3",
  more: "M3.5 8h.01M8 8h.01M12.5 8h.01",
  sun: "M8 5.2a2.8 2.8 0 1 0 0 5.6a2.8 2.8 0 1 0 0-5.6M8 1.5v1.3M8 13.2v1.3M1.5 8h1.3M13.2 8h1.3M3.4 3.4l.9.9M11.7 11.7l.9.9M3.4 12.6l.9-.9M11.7 4.3l.9-.9",
  moon: "M13 9.6A5.5 5.5 0 0 1 6.4 3a5.5 5.5 0 1 0 6.6 6.6Z",
  image: "M2.5 3.5h11v9h-11zM2.5 10.5l3-3 3 3 2-2 3 3M10.2 6.2h.01",
  download: "M8 2.5v7.5M5 7.5l3 3 3-3M3 12v1.5h10V12",
  chevronDown: "M4.5 6.5l3.5 3.5 3.5-3.5",
  expand: "M9.5 2.5h4v4M13.5 2.5l-4.5 4.5M6.5 13.5h-4v-4M2.5 13.5l4.5-4.5",
  table: "M2.5 3.5h11v9h-11zM2.5 6.5h11M2.5 9.5h11M6.5 6.5v6",
  history: "M2.8 8a5.2 5.2 0 1 0 1.5-3.7M2.5 2.8v2.4h2.4M8 5.3V8l1.8 1.3",
  terminal: "M2.5 3.5h11v9h-11zM5 7l2 1.5L5 10M8.5 10.5h2.5",
  card: "M2.5 3.5h11v9h-11zM4.5 6h5M4.5 8.5h7M4.5 10.5h3",
  pencil: "M10.5 2.8l2.7 2.7-7.4 7.4H3.1v-2.7zM9 4.3l2.7 2.7",
  globe: "M8 2a6 6 0 1 0 0 12A6 6 0 1 0 8 2M2 8h12M8 2c-1.9 1.7-2.6 3.7-2.6 6s.7 4.3 2.6 6M8 2c1.9 1.7 2.6 3.7 2.6 6s-.7 4.3-2.6 6",
} as const;
export type IconName = keyof typeof PATHS;

export function Icon({ name, size = 16 }: { name: IconName; size?: number }) {
  return (
    <svg className="icon" width={size} height={size} viewBox="0 0 16 16" aria-hidden="true">
      {name === "info" && <circle cx="8" cy="8" r="6" fill="none" stroke="currentColor" strokeWidth="1.5" />}
      <path d={PATHS[name]} fill="none" stroke="currentColor" strokeWidth={name === "more" ? 2.4 : 1.5} strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
