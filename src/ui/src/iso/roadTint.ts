/**
 * Per-pixel hue coloring for the sleek black road ("lingua nera") -> UBS Red liquidity gradient.
 * Caches quantized 128x96 offscreen canvases per source HTMLImageElement (WeakMap) so frame redraws stay < 1ms.
 */

const QUANT_STEPS = 24;

interface CachedSource {
  pixels: Uint8ClampedArray;
  width: number;
  height: number;
  stops: Map<number, HTMLCanvasElement>;
}

const sourceCache = new WeakMap<HTMLImageElement, CachedSource>();
let readCanvas: HTMLCanvasElement | null = null;
let readCtx: CanvasRenderingContext2D | null = null;

function lerpByte(a: number, b: number, t: number): number {
  const v = Math.round(a + (b - a) * t);
  return v < 0 ? 0 : v > 255 ? 255 : v;
}

function getSourceData(img: HTMLImageElement): CachedSource | null {
  const cached = sourceCache.get(img);
  if (cached) return cached;

  const w = img.naturalWidth || img.width;
  const h = img.naturalHeight || img.height;
  if (!w || !h) return null;

  if (!readCanvas) {
    readCanvas = document.createElement("canvas");
    readCtx = readCanvas.getContext("2d", { willReadFrequently: true });
  }
  if (!readCtx || !readCanvas) return null;

  if (readCanvas.width !== w || readCanvas.height !== h) {
    readCanvas.width = w;
    readCanvas.height = h;
  }
  readCtx.clearRect(0, 0, w, h);
  readCtx.drawImage(img, 0, 0, w, h);
  const imgData = readCtx.getImageData(0, 0, w, h);

  const entry: CachedSource = {
    pixels: imgData.data,
    width: w,
    height: h,
    stops: new Map(),
  };
  sourceCache.set(img, entry);
  return entry;
}

/**
 * Returns a crisp offscreen canvas containing the road/bleed ribbon tinted along
 * sleek charcoal black (t = 0) -> dark oxblood -> vivid UBS Red #e60000 (t = 1).
 */
export function getTintedRibbon(
  img: HTMLImageElement | undefined,
  liquidityT: number
): HTMLCanvasElement | HTMLImageElement | undefined {
  if (!img) return undefined;
  const clamped = Math.max(0, Math.min(1, liquidityT));
  const stop = Math.round(clamped * QUANT_STEPS);
  const t = stop / QUANT_STEPS;

  const src = getSourceData(img);
  if (!src) return img;

  const existing = src.stops.get(stop);
  if (existing) return existing;

  const outCanvas = document.createElement("canvas");
  outCanvas.width = src.width;
  outCanvas.height = src.height;
  const ctx = outCanvas.getContext("2d");
  if (!ctx) return img;

  const outData = ctx.createImageData(src.width, src.height);
  const s = src.pixels;
  const d = outData.data;

  // Precompute palette stops for this quantized liquidity value
  const curbR = lerpByte(76, 84, t),
    curbG = lerpByte(82, 22, t),
    curbB = lerpByte(94, 28, t);
  const cenR = lerpByte(62, 255, t),
    cenG = lerpByte(68, 164, t),
    cenB = lerpByte(78, 164, t);
  const hiR = lerpByte(48, 255, t),
    hiG = lerpByte(52, 54, t),
    hiB = lerpByte(62, 50, t);
  const midR = lerpByte(30, 230, t),
    midG = lerpByte(33, 4, t),
    midB = lerpByte(41, 6, t);
  const dkR = lerpByte(20, 166, t),
    dkG = lerpByte(22, 4, t),
    dkB = lerpByte(28, 8, t);

  for (let i = 0; i < s.length; i += 4) {
    const a = s[i + 3];
    if (a === 0) continue;

    const r = s[i];
    const b = s[i + 2];
    if (b > r + 20) {
      d[i] = curbR;
      d[i + 1] = curbG;
      d[i + 2] = curbB;
    } else if (r >= 210) {
      d[i] = cenR;
      d[i + 1] = cenG;
      d[i + 2] = cenB;
    } else if (r >= 160) {
      d[i] = hiR;
      d[i + 1] = hiG;
      d[i + 2] = hiB;
    } else if (r >= 115) {
      d[i] = midR;
      d[i + 1] = midG;
      d[i + 2] = midB;
    } else {
      d[i] = dkR;
      d[i + 1] = dkG;
      d[i + 2] = dkB;
    }
    d[i + 3] = a;
  }

  ctx.putImageData(outData, 0, 0);
  src.stops.set(stop, outCanvas);
  return outCanvas;
}
