/**
 * Crisp 14x14 retro pixel-art emoji sprites (happy & sad) rendered once to
 * offscreen canvases so they scale with razor-sharp pixel edges above Alexia.
 */

export type EmojiMood = "happy" | "sad";

const PALETTE: Record<string, string> = {
  ".": "",
  O: "#1f1916", // crisp dark pixel outline & facial features
  Y: "#ffd53d", // bright cheerful yellow
  G: "#f59e0b", // warm golden lower shading
  S: "#f3c73b", // slightly muted sad yellow
  M: "#ca8a04", // deeper sad lower shading
  W: "#ffffff", // teeth / highlight
  B: "#fb7185", // rosy pink blush
  R: "#e60000", // UBS red heart-eyes
  T: "#38bdf8", // light cyan teardrop
  D: "#0284c7", // deeper blue teardrop
};

const HAPPY_GRIDS: string[][] = [
  // 0: Beaming ^_^ grin + rosy blush
  [
    "....OOOOOO....",
    "..OOYYYYYYOO..",
    ".OYYYYYYYYYYO.",
    ".OYYYYYYYYYYO.",
    "OYYYOYYYYOYYYO",
    "OYYOYOYYOYOYYO",
    "OBBYYYYYYYYBBO",
    "OYYYYYYYYYYYYO",
    "OYYOWWWWWWOYYO",
    "OGYYOOOOOOYYGO",
    ".OGYYYYYYYYGO.",
    ".OOGGGGGGGGOO.",
    "..OOGGGGGGOO..",
    "....OOOOOO....",
  ],
  // 1: Heart-eyes smile
  [
    "....OOOOOO....",
    "..OOYYYYYYOO..",
    ".OYYYYYYYYYYO.",
    ".OYRYRYYRYRYO.",
    "OYYRRRYYRRRYYO",
    "OYYRRRYYRRRYYO",
    "OYYYROYYORYYYO",
    "OYYYYYYYYYYYYO",
    "OYYYOWWWWOYYYO",
    "OGYYYOOOOYYYGO",
    ".OGYYYYYYYYGO.",
    ".OOGGGGGGGGOO.",
    "..OOGGGGGGOO..",
    "....OOOOOO....",
  ],
  // 2: Bright open-eye grin + rosy blush
  [
    "....OOOOOO....",
    "..OOYYYYYYOO..",
    ".OYYYYYYYYYYO.",
    ".OYYYYYYYYYYO.",
    "OYYOOYYYYOOYYO",
    "OYYOOYYYYOOYYO",
    "OBBYYYYYYYYBBO",
    "OYYYOOOOOOYYYO",
    "OYYOWWWWWWOYYO",
    "OGYYOOOOOOYYGO",
    ".OGYYYYYYYYGO.",
    ".OOGGGGGGGGOO.",
    "..OOGGGGGGOO..",
    "....OOOOOO....",
  ],
];

const SAD_GRIDS: string[][] = [
  // 0: Frown + falling teardrop
  [
    "....OOOOOO....",
    "..OOSSSSSSOO..",
    ".OSSSSSSSSSSO.",
    ".OSSSSSSSSSSO.",
    "OSSOOSSSSOOSSO",
    "OSSOOSSSSOOSSO",
    "OSSTSSSSSSSSSO",
    "OSTDTSSSSSSSSO",
    "OSSSSOOOOSSSSO",
    "OMSSOSSSSOSSMO",
    ".OMOSSSSSSOMO.",
    ".OOMMMMMMMMOO.",
    "..OOMMMMMMOO..",
    "....OOOOOO....",
  ],
  // 1: Crying tear streams
  [
    "....OOOOOO....",
    "..OOSSSSSSOO..",
    ".OSSSSSSSSSSO.",
    ".OSSSSSSSSSSO.",
    "OSSOSSSSSSOSSO",
    "OSSOOSSSSOOSSO",
    "OSTDSSSSSSDTSO",
    "OSTDSSSSSSDTSO",
    "OSTDSOWWOSDTSO",
    "OMTDSOOOOSDTMO",
    ".OMTDSSSSDTMSO",
    ".OOMMMMMMMMOO.",
    "..OOMMMMMMOO..",
    "....OOOOOO....",
  ],
  // 2: Sad droop + sweat drop
  [
    "....OOOOOO....",
    "..OOSSSSSSOO..",
    ".OSSSSSSSSSSO.",
    ".OSSSSSSSSSSO.",
    "OSSOOSSSSOOTSO",
    "OSSOOSSSSOOTDO",
    "OSSSSSSSSSSSSO",
    "OSSSSSSSSSSSSO",
    "OSSSSOOOOSSSSO",
    "OMSSOSSSSOSSMO",
    ".OMOSSSSSSOMO.",
    ".OOMMMMMMMMOO.",
    "..OOMMMMMMOO..",
    "....OOOOOO....",
  ],
];

function renderGridToCanvas(grid: string[]): HTMLCanvasElement {
  const h = grid.length;
  const w = grid[0].length;
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext("2d");
  if (!ctx) return canvas;

  for (let y = 0; y < h; y++) {
    const row = grid[y];
    for (let x = 0; x < w; x++) {
      const ch = row[x];
      const color = PALETTE[ch];
      if (!color) continue;
      ctx.fillStyle = color;
      ctx.fillRect(x, y, 1, 1);
    }
  }
  return canvas;
}

let cachedHappy: HTMLCanvasElement[] | null = null;
let cachedSad: HTMLCanvasElement[] | null = null;

export function getPixelEmojiSprite(mood: EmojiMood, variantIdx: number): HTMLCanvasElement {
  if (!cachedHappy) cachedHappy = HAPPY_GRIDS.map(renderGridToCanvas);
  if (!cachedSad) cachedSad = SAD_GRIDS.map(renderGridToCanvas);
  const bank = mood === "happy" ? cachedHappy : cachedSad;
  return bank[Math.abs(variantIdx) % bank.length];
}
