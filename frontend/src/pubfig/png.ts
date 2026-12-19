// PNG export of a publication figure (generic): rasterise the SVG at a given dpi and write that dpi into the
// file (pHYs), so Word / LaTeX place it at its physical width (3.5 in / 7 in).
import type { Figure } from "./theme";

const CRC_TABLE = (() => {
  const t = new Uint32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    t[n] = c >>> 0;
  }
  return t;
})();

function crc32(bytes: Uint8Array): number {
  let c = 0xffffffff;
  for (const b of bytes) c = CRC_TABLE[(c ^ b) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

/** PNG bytes with a pHYs chunk saying `dpi` (pixels per metre), replacing any existing one. */
export function pngWithDpi(png: Uint8Array, dpi: number): Uint8Array {
  const ppm = Math.round(dpi / 0.0254);
  const chunks: Uint8Array[] = [png.slice(0, 8)];
  let i = 8;
  let inserted = false;
  while (i < png.length) {
    const len = new DataView(png.buffer, png.byteOffset + i, 4).getUint32(0);
    const type = String.fromCharCode(...png.slice(i + 4, i + 8));
    const end = i + 12 + len;
    if (type !== "pHYs") chunks.push(png.slice(i, end));
    if (type === "IHDR" && !inserted) {
      const body = new Uint8Array(13);
      body.set([0x70, 0x48, 0x59, 0x73]); // "pHYs"
      const dv = new DataView(body.buffer);
      dv.setUint32(4, ppm);
      dv.setUint32(8, ppm);
      body[12] = 1; // unit: metre
      const chunk = new Uint8Array(4 + 13 + 4);
      new DataView(chunk.buffer).setUint32(0, 9);
      chunk.set(body, 4);
      new DataView(chunk.buffer).setUint32(17, crc32(body));
      chunks.push(chunk);
      inserted = true;
    }
    i = end;
  }
  const out = new Uint8Array(chunks.reduce((a, c) => a + c.length, 0));
  let o = 0;
  for (const c of chunks) {
    out.set(c, o);
    o += c.length;
  }
  return out;
}

/** Width, height and dpi (from pHYs) of PNG bytes. */
export function pngInfo(png: Uint8Array): { width: number; height: number; dpi: number | null } {
  const dv = new DataView(png.buffer, png.byteOffset);
  const width = dv.getUint32(16);
  const height = dv.getUint32(20);
  let i = 8;
  while (i < png.length) {
    const len = dv.getUint32(i);
    const type = String.fromCharCode(...png.slice(i + 4, i + 8));
    if (type === "pHYs") return { width, height, dpi: Math.round((dv.getUint32(i + 8) * 0.0254) * 10) / 10 };
    i += 12 + len;
  }
  return { width, height, dpi: null };
}

export function toBase64(bytes: Uint8Array): string {
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

/** Rasterise the figure SVG at `dpi` (browser only). */
export async function renderPng(fig: Figure, dpi = 300): Promise<Uint8Array> {
  const w = Math.round(fig.widthIn * dpi);
  const h = Math.round(fig.heightIn * dpi);
  const img = new Image();
  img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(fig.svg);
  await img.decode();
  const c = document.createElement("canvas");
  c.width = w;
  c.height = h;
  const ctx = c.getContext("2d")!;
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, w, h);
  ctx.drawImage(img, 0, 0, w, h);
  const blob: Blob = await new Promise((res, rej) => c.toBlob((b) => (b ? res(b) : rej(new Error("PNG encoding failed"))), "image/png"));
  return pngWithDpi(new Uint8Array(await blob.arrayBuffer()), dpi);
}
