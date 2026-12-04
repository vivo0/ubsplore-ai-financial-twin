import React, { useEffect, useMemo, useRef, useState } from "react";
import { Flag, Info, LocateFixed, Maximize, TriangleAlert } from "lucide-react";
import type { BranchNode } from "../connector/engine";
import { monthIndex, monthName } from "../connector/twin";
import { numberFormat, t, useT } from "../i18n";
import { goalFlagsAt, type GoalFlag } from "../iso/goalFlags";
import { bounds, useBands, useUnsustainableShare } from "./useStateRanges";
import {
  buildIsoLayout,
  cellKey,
  directionBetween,
  findWalkPath,
  gridToScreen,
  HALF_H,
  HALF_W,
  screenToGrid,
  TILE_H,
  TILE_W,
  type Facing,
  type IsoViewMode,
  type IsoWorldLayout,
  type PathCell,
} from "../iso/layoutTree";
import { getPixelEmojiSprite, type EmojiMood } from "../iso/pixelEmojis";
import { getTintedRibbon } from "../iso/roadTint";
import { loadTileAtlas, type TileAtlas, type WorldTheme } from "../iso/tileLoader";
import { buildWorldDecor } from "../iso/worldDecor";

interface EmojiPopup {
  x: number;
  y: number;
  vx: number;
  vy: number;
  mood: EmojiMood;
  variantIdx: number;
  age: number;
  duration: number;
  phase: number;
}

const PROP_W = 128;
const PROP_H = 160;
const PROP_Y_OFFSET = 64;
const ISLAND_CORNER_RADIUS = 27;

/** Crisp pixelated disc (`fillRect` staircase) replacing smooth vector `arc`. */
function drawPixelCircle(
  ctx: CanvasRenderingContext2D,
  cx: number,
  cy: number,
  size: "sm" | "md" | "lg"
): void {
  const x0 = Math.round(cx);
  const y0 = Math.round(cy);
  if (size === "sm") {
    // 5x5 pixel circle (3, 5, 5, 5, 3)
    ctx.fillRect(x0 - 1, y0 - 2, 3, 1);
    ctx.fillRect(x0 - 2, y0 - 1, 5, 3);
    ctx.fillRect(x0 - 1, y0 + 2, 3, 1);
  } else if (size === "md") {
    // 7x7 pixel circle (3, 5, 7, 7, 7, 5, 3)
    ctx.fillRect(x0 - 1, y0 - 3, 3, 1);
    ctx.fillRect(x0 - 2, y0 - 2, 5, 1);
    ctx.fillRect(x0 - 3, y0 - 1, 7, 3);
    ctx.fillRect(x0 - 2, y0 + 2, 5, 1);
    ctx.fillRect(x0 - 1, y0 + 3, 3, 1);
  } else {
    // 8x8 chunky 2x-pixel circle (4, 8, 8, 4) -> 2px staircase steps
    ctx.fillRect(x0 - 2, y0 - 4, 4, 2);
    ctx.fillRect(x0 - 4, y0 - 2, 8, 4);
    ctx.fillRect(x0 - 2, y0 + 2, 4, 2);
  }
}

/** Draw a crisp, opaque RPG pixel-art rectangle with stepped 2px border & offset pixel shadow. */
function drawPixelBadgeBox(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  fill: string,
  border: string,
  px = 2
): void {
  const rx = Math.round(x);
  const ry = Math.round(y);
  const rw = Math.round(w);
  const rh = Math.round(h);

  ctx.fillStyle = "rgba(0, 0, 0, 0.55)";
  ctx.fillRect(rx + px, ry + px, rw, rh);

  ctx.fillStyle = border;
  ctx.fillRect(rx + px, ry, rw - px * 2, rh);
  ctx.fillRect(rx, ry + px, rw, rh - px * 2);

  ctx.fillStyle = fill;
  ctx.fillRect(rx + px, ry + px, rw - px * 2, rh - px * 2);
}

/** Crisp 2px-block isometric pixel ellipse ring under character. */
function drawPixelEllipseRing(
  ctx: CanvasRenderingContext2D,
  cx: number,
  cy: number,
  rxSteps: number,
  rySteps: number,
  px = 2
): void {
  const x0 = Math.round(cx);
  const y0 = Math.round(cy);
  for (let gy = -rySteps; gy <= rySteps; gy++) {
    for (let gx = -rxSteps; gx <= rxSteps; gx++) {
      const d = (gx * gx) / (rxSteps * rxSteps) + (gy * gy) / (rySteps * rySteps);
      if (d <= 1.08 && d >= 0.62) {
        ctx.fillRect(x0 + gx * px, y0 + gy * px, px, px);
      }
    }
  }
}

function drawSlicedSway(
  ctx: CanvasRenderingContext2D,
  img: HTMLImageElement,
  dx: number,
  dy: number,
  slices: ReadonlyArray<readonly [number, number, number]>
): void {
  for (const [sy, ey, shiftX] of slices) {
    const sh = ey - sy;
    ctx.drawImage(img, 0, sy, PROP_W, sh, Math.round(dx + shiftX), dy + sy, PROP_W, sh);
  }
}

/** Animate a ground animal walking, turning around, and pausing to graze inside its tile. */
function drawWanderingAnimal(
  ctx: CanvasRenderingContext2D,
  img: HTMLImageElement,
  x: number,
  topY: number,
  gx: number,
  gy: number,
  now: number,
  naturalDir: 1 | -1,
  maxX: number,
  maxY: number,
  periodMs: number
): void {
  const hashOff = Math.abs((gx * 37 + gy * 73) % 97) / 97;
  const p = ((now / periodMs + hashOff) % 1 + 1) % 1;
  const smooth = (t: number) => t * t * (3 - 2 * t);

  let dx = 0;
  let dy = 0;
  let dir: 1 | -1 = naturalDir;
  let stepBounce = 0;
  let grazeBob = 0;

  if (p < 0.34) {
    const u = p / 0.34;
    dx = (-1 + 2 * smooth(u)) * maxX;
    dy = Math.sin(u * Math.PI) * maxY;
    dir = 1;
    stepBounce = Math.abs(Math.sin(u * Math.PI * 5)) * -2.2;
  } else if (p < 0.52) {
    dx = maxX;
    dir = p > 0.48 ? -1 : 1;
    grazeBob = Math.sin((p - 0.34) * 35) > 0 ? 1 : 0;
  } else if (p < 0.84) {
    const u = (p - 0.52) / 0.32;
    dx = (1 - 2 * smooth(u)) * maxX;
    dy = -Math.sin(u * Math.PI) * maxY;
    dir = -1;
    stepBounce = Math.abs(Math.sin(u * Math.PI * 5)) * -2.2;
  } else {
    dx = -maxX;
    dir = p > 0.96 ? 1 : -1;
    grazeBob = Math.sin((p - 0.84) * 38) > 0 ? 1 : 0;
  }

  const cx = Math.round(x + HALF_W + dx);
  const drawY = Math.round(topY + dy + stepBounce + grazeBob);
  const flip = dir !== naturalDir;

  ctx.save();
  ctx.translate(cx, drawY);
  if (flip) ctx.scale(-1, 1);
  ctx.drawImage(img, -HALF_W, 0, PROP_W, PROP_H);
  ctx.restore();
}

/** Draw flora with gentle wind-wave sway and subtle living details on cottages/lamps. */
function drawLivingProp(
  ctx: CanvasRenderingContext2D,
  propName: string,
  img: HTMLImageElement,
  x: number,
  y: number,
  gx: number,
  gy: number,
  now: number,
  catImg?: HTMLImageElement
): void {
  const topY = y - PROP_Y_OFFSET;
  const phase = now / 720 - gx * 0.44 - gy * 0.28;
  const wind = Math.sin(phase) * 0.72 + Math.sin(phase * 1.9 + gx) * 0.28;

  if (propName === "prop_pine_0" || propName === "prop_pine_1") {
    drawSlicedSway(ctx, img, x, topY, [
      [0, 44, Math.round(wind * 3.1)],
      [44, 68, Math.round(wind * 2.1)],
      [68, 88, Math.round(wind * 1.1)],
      [88, PROP_H, 0],
    ]);
    return;
  }

  if (propName === "prop_bush") {
    drawSlicedSway(ctx, img, x, topY, [
      [0, 96, Math.round(wind * 2.0)],
      [96, PROP_H, 0],
    ]);
    return;
  }

  if (propName === "prop_tall_grass") {
    const gPhase = now / 490 - gx * 0.55 - gy * 0.35;
    const grassWind = Math.sin(gPhase) * 0.78 + Math.sin(gPhase * 1.85 + gy) * 0.22;
    drawSlicedSway(ctx, img, x, topY, [
      [0, 86, Math.round(grassWind * 2.9)],
      [86, 94, Math.round(grassWind * 1.5)],
      [94, PROP_H, 0],
    ]);
    // Fluttering butterfly over ~1 in 5 grass tufts
    if (Math.abs(gx * 7 + gy * 13) % 5 === 0) {
      const bfT = now / 450 + gx + gy;
      const bx = Math.round(x + 64 + Math.sin(bfT) * 14);
      const by = Math.round(topY + 68 + Math.cos(bfT * 1.6) * 8);
      const wingOpen = Math.floor(now / 150 + gx) % 2 === 0;
      const bCol = (gx + gy) % 2 === 0 ? "#ffe770" : "#ff4d4d";
      ctx.fillStyle = "#141720";
      ctx.fillRect(bx, by, 2, 3);
      ctx.fillStyle = bCol;
      if (wingOpen) {
        ctx.fillRect(bx - 3, by - 1, 3, 3);
        ctx.fillRect(bx + 2, by - 1, 3, 3);
      } else {
        ctx.fillRect(bx - 1, by - 2, 2, 3);
        ctx.fillRect(bx + 1, by - 2, 2, 3);
      }
    }
    return;
  }

  if (propName === "prop_cow_0" || propName === "prop_cow_1") {
    drawWanderingAnimal(ctx, img, x, topY, gx, gy, now, propName === "prop_cow_0" ? 1 : -1, 14, 5, 9600);
    return;
  }

  if (propName === "prop_sheep_0" || propName === "prop_sheep_1") {
    drawWanderingAnimal(ctx, img, x, topY, gx, gy, now, propName === "prop_sheep_0" ? 1 : -1, 16, 6, 7800);
    return;
  }

  if (propName === "prop_fox_0") {
    drawWanderingAnimal(ctx, img, x, topY, gx, gy, now, 1, 18, 7, 6400);
    return;
  }

  if (propName === "prop_cat_0") {
    ctx.drawImage(img, x, topY, PROP_W, PROP_H);
    return;
  }

  ctx.drawImage(img, x, topY, PROP_W, PROP_H);

  if (propName === "prop_chalet" || propName === "prop_house_blue" || propName === "prop_cottage_modest") {
    if (catImg && Math.abs(gx * 17 + gy * 31) % 2 === 0) {
      // Curled-up sleeping cat snugly tucked right against the cottage front wall
      const onLeft = Math.abs(gx + gy * 3) % 2 === 0;
      const breathY = Math.sin(now / 950 + gx + gy) > 0.35 ? -1 : 0;
      const catX = onLeft ? x - 16 : x + 14;
      const catY = topY + 10 + breathY;
      ctx.save();
      if (!onLeft) {
        ctx.translate(Math.round(catX + HALF_W), Math.round(catY));
        ctx.scale(-1, 1);
        ctx.drawImage(catImg, -HALF_W, 0, PROP_W, PROP_H);
      } else {
        ctx.drawImage(catImg, catX, catY, PROP_W, PROP_H);
      }
      ctx.restore();

      // Tiny peaceful sleeping pixel "z" drifting softly upward
      const zLife = (now / 2200 + Math.abs(gx * 0.23 + gy * 0.41)) % 1;
      const zx = Math.round(catX + 62 + Math.sin(zLife * 4) * 2);
      const zy = Math.round(catY + 88 - zLife * 14);
      const za = (1 - zLife) * 0.72;
      ctx.fillStyle = `rgba(30, 41, 59, ${za.toFixed(3)})`;
      ctx.fillRect(zx, zy, 3, 1);
      ctx.fillRect(zx + 1, zy + 1, 1, 1);
      ctx.fillRect(zx, zy + 2, 3, 1);
    }
  }

  if (propName === "prop_chalet") {
    // Cozy rising pixel-art smoke puffs curling out of the red-roof chalet chimney (cx=76, sy=46 in 2x)
    ctx.save();
    for (let i = 0; i < 5; i++) {
      const life = (now / 2600 + gx * 0.37 + gy * 0.53 + i * 0.2) % 1;
      const sx = Math.round(x + 74 + Math.sin(life * 6.5 + i * 1.3) * 3.5 + life * 16);
      const sy = Math.round(topY + 42 - life * 34);
      const size = life < 0.25 ? 4 : life < 0.65 ? 6 : 8;
      const alpha = (1 - life) * (life < 0.12 ? life / 0.12 : 0.85);
      // Darker slate puff base for clear contrast against light-blue sky, plus bright smoke highlight
      ctx.fillStyle = `rgba(100, 116, 139, ${(alpha * 0.72).toFixed(3)})`;
      ctx.fillRect(sx, sy, size, size);
      ctx.fillStyle = `rgba(241, 245, 249, ${(alpha * 0.85).toFixed(3)})`;
      ctx.fillRect(sx, sy, Math.max(2, size - 2), Math.max(2, size - 2));
    }
    ctx.restore();
  } else if (propName === "prop_lamp") {
    const shimmer = 0.24 + 0.18 * (0.5 + 0.5 * Math.sin(now / 360 + gx + gy));
    ctx.save();
    ctx.fillStyle = `rgba(255, 224, 130, ${shimmer.toFixed(3)})`;
    ctx.fillRect(Math.round(x + 56), Math.round(y - 8), 12, 12);
    ctx.restore();
  }
}

/** Draw roadside goal flag with a subtle fluttering pennant ripple while pole stays anchored. */
function drawFlutteringGoalFlag(
  ctx: CanvasRenderingContext2D,
  img: HTMLImageElement,
  x: number,
  y: number,
  gx: number,
  now: number
): void {
  const waveY = Math.round(Math.sin(now / 300 - gx * 0.6) * 1.35);
  // Left anchored pole (sx=0..33)
  ctx.drawImage(img, 0, 0, 33, TILE_H, x, y, 33, TILE_H);
  // Right fluttering pennant (sx=33..TILE_W)
  ctx.drawImage(img, 33, 0, TILE_W - 33, TILE_H, x + 33, y + waveY, TILE_W - 33, TILE_H);
}

interface Props {
  mobile: boolean;
  nodes: Record<string, BranchNode>;
  rootId: string;
  activeNodeId: string;
  layout: IsoWorldLayout;
  currentCellKey: string;
  currentMonth: number;
  onArriveCell: (cell: PathCell) => void;
  centerSignal: number;
  fitSignal: number;
  zoomSignal: { delta: number; seq: number };
}

function hashTile(gx: number, gy: number): number {
  const n = Math.imul(gx, 374761393) + Math.imul(gy, 668265263);
  const h = Math.imul(n ^ (n >>> 13), 1274126177);
  return Math.abs((h ^ (h >>> 16)) % 6);
}

function fmtChf(v: number): string {
  const sign = v < 0 ? "-" : "";
  return `${sign}CHF ${numberFormat({ maximumFractionDigits: 0 }).format(Math.abs(Math.round(v)))}`;
}

function cameraBounds({ minDiag, maxDiag, minSpan, maxSpan }: IsoWorldLayout["island"]) {
  // The terrain ends at the border tile centers. Inset the rectangle just
  // enough to keep its corners on the rounded, pixelated ground surface.
  const inset = Math.ceil(ISLAND_CORNER_RADIUS * (1 - Math.SQRT1_2)) + 2;
  return {
    left: (minSpan + 1) * HALF_W + inset, right: (maxSpan + 1) * HALF_W - inset,
    top: (minDiag + 1) * HALF_H + inset, bottom: (maxDiag + 1) * HALF_H - inset,
  };
}

function minimumMapZoom(rect: DOMRect, bounds: ReturnType<typeof cameraBounds>) {
  return Math.max(rect.width / (bounds.right - bounds.left), rect.height / (bounds.bottom - bounds.top));
}

function limitZoom(requested: number, mobile: boolean, rect: DOMRect, layout: IsoWorldLayout) {
  if (!mobile) return Math.max(0.35, Math.min(2.2, requested));
  return Math.max(minimumMapZoom(rect, cameraBounds(layout.island)), Math.min(2, requested));
}

function constrainCamera(cam: { x: number; y: number; zoom: number; atMinimumZoom: boolean }, rect: DOMRect, layout: IsoWorldLayout) {
  if (!rect.width || !rect.height) return;
  const bounds = cameraBounds(layout.island);
  const { left, right, top, bottom } = bounds;
  const minimum = minimumMapZoom(rect, bounds);
  cam.atMinimumZoom = cam.atMinimumZoom || cam.zoom <= minimum;
  cam.zoom = cam.atMinimumZoom ? minimum : Math.max(minimum, Math.min(2, cam.zoom));
  const halfWidth = rect.width / (2 * cam.zoom), halfHeight = rect.height / (2 * cam.zoom);
  // The signposts mark the centers of the actual paths (just one on a fresh map).
  let firstLane = Infinity, lastLane = -Infinity;
  for (const sign of layout.signposts) {
    const lane = gridToScreen(sign.endGx, sign.endGy).x + HALF_W;
    firstLane = Math.min(firstLane, lane);
    lastLane = Math.max(lastLane, lane);
  }
  const laneX = Math.max(firstLane, Math.min(lastLane, cam.x));
  cam.x = 2 * halfWidth >= right - left ? (left + right) / 2
    : Math.max(left + halfWidth, Math.min(right - halfWidth, laneX));
  cam.y = 2 * halfHeight >= bottom - top ? (top + bottom) / 2
    : Math.max(top + halfHeight, Math.min(bottom - halfHeight, cam.y));
}

export const IsometricCanvas: React.FC<Props> = ({
  mobile,
  nodes,
  rootId,
  activeNodeId,
  layout,
  currentCellKey,
  currentMonth,
  onArriveCell,
  centerSignal,
  fitSignal,
  zoomSignal,
}) => {
  const tr = useT();
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const theme: WorldTheme = "ubs";
  const [desktopView, setViewMode] = useState<IsoViewMode>("vertical");
  const viewMode = mobile ? "vertical" : desktopView;
  const [atlas, setAtlas] = useState<TileAtlas | null>(null);
  const [hoveredCell, setHoveredCell] = useState<PathCell | null>(null);
  const [statsOpen, setStatsOpen] = useState(false);
  const hudRef = useRef<HTMLDivElement | null>(null);

  const camRef = useRef({ x: 0, y: 0, zoom: 1.0, initialized: false, atMinimumZoom: false });
  const followingWalk = useRef(false);
  const pointers = useRef(new Map<number, { x: number; y: number }>());
  const tapStart = useRef<{ x: number; y: number } | null>(null);

  const activeLayout = useMemo(() => {
    if (viewMode === "vertical") return layout;
    return buildIsoLayout(nodes, rootId, layout.totalSteps * layout.monthsPerTile, layout.monthsPerTile, "oblique");
  }, [viewMode, layout, nodes, rootId]);

  const resolvedCellKey = useMemo(() => {
    if (viewMode === "vertical") return currentCellKey;
    const srcCell = layout.cells.get(currentCellKey);
    if (srcCell) {
      const mapped = activeLayout.nodeStepToKey.get(`${srcCell.nodeId}:${srcCell.step}`);
      if (mapped) return mapped;
    }
    const step = Math.min(activeLayout.totalSteps - 1, Math.floor(currentMonth / activeLayout.monthsPerTile));
    return (
      activeLayout.nodeStepToKey.get(`${activeNodeId}:${step}`) ??
      activeLayout.nodeStepToKey.get(`${rootId}:0`) ??
      "0,0"
    );
  }, [viewMode, layout, currentCellKey, activeLayout, activeNodeId, currentMonth, rootId]);

  const charRef = useRef<{
    gx: number;
    gy: number;
    facing: Facing;
    walkQueue: PathCell[];
    segmentStart: { gx: number; gy: number };
    segmentT: number;
    animClock: number;
    cellKey: string;
  }>({
    gx: 0,
    gy: 0,
    facing: "NE",
    walkQueue: [],
    segmentStart: { gx: 0, gy: 0 },
    segmentT: 1,
    animClock: 0,
    cellKey: resolvedCellKey,
  });

  const decor = useMemo(() => buildWorldDecor(nodes, rootId, activeLayout), [nodes, rootId, activeLayout]);

  const themeRef = useRef<WorldTheme>(theme);
  const emojiPopupsRef = useRef<EmojiPopup[]>([]);
  const lastEmojiNodeIdRef = useRef<string | null>(null);
  const hoveredKeyRef = useRef<string | null>(null);
  const layoutRef = useRef(activeLayout);
  const decorRef = useRef(decor);
  const nodesRef = useRef(nodes);
  const activeIdRef = useRef(activeNodeId);
  const rootIdRef = useRef(rootId);
  const monthRef = useRef(currentMonth);
  const onArriveRef = useRef(onArriveCell);

  themeRef.current = theme;
  layoutRef.current = activeLayout;
  decorRef.current = decor;
  nodesRef.current = nodes;
  activeIdRef.current = activeNodeId;
  rootIdRef.current = rootId;
  monthRef.current = currentMonth;
  onArriveRef.current = onArriveCell;

  useEffect(() => {
    let active = true;
    loadTileAtlas(theme)
      .then((a) => {
        if (active) setAtlas(a);
      })
      .catch(console.error);
    return () => {
      active = false;
    };
  }, [theme]);

  const evaluateBranchMood = (nodeId: string, entryMonth: number): EmojiMood => {
    const node = nodesRef.current[nodeId];
    if (!node) return "happy";
    const s = node.res.series;
    const len = s.month.length;
    if (len === 0) return "happy";
    const forkM = Math.max(0, Math.min(node.forkMonth, len - 1));
    const startM = Math.max(0, Math.min(entryMonth, len - 1));
    const endM = len - 1;

    // Sad only when the plan runs out of money. Using the overdraft within the limit is not a failure.
    const closingBad = s.cash[endM] < 0 || s.shortfall[endM] > 0.5;
    if (closingBad) return "sad";

    const entryBad = s.cash[forkM] < 0 || s.shortfall[forkM] > 0.5;
    if (entryBad) {
      // Entered while already in negative, yet closing balance recovers into positive
      return "happy";
    }

    const checkFrom = Math.max(forkM, startM);
    for (let m = checkFrom; m <= endM; m++) {
      if (s.shortfall[m] > 0.5 || s.cash[m] < 0) {
        return "sad";
      }
    }
    return "happy";
  };

  const spawnEmojiBurst = (gx: number, gy: number, mood: EmojiMood, count = 4) => {
    const sp = gridToScreen(gx, gy);
    const baseX = sp.x + HALF_W;
    const baseY = sp.y + HALF_H - 54;
    const offsets = [-24, -8, 10, 26, -16];
    const nowSec = performance.now();

    for (let i = 0; i < count; i++) {
      const spreadX = offsets[i % offsets.length] + ((i % 2 === 0 ? -1 : 1) * 3);
      emojiPopupsRef.current.push({
        x: baseX + spreadX,
        y: baseY + (i % 2) * -6,
        vx: spreadX * (mood === "happy" ? 0.55 : 0.35),
        vy: mood === "happy" ? -(44 + (i % 3) * 12) : -(16 + (i % 2) * 8),
        mood,
        variantIdx: (Math.floor(nowSec) + i) % 3,
        age: -i * 0.065,
        duration: 1.45,
        phase: i * 1.7,
      });
    }
    if (emojiPopupsRef.current.length > 28) {
      emojiPopupsRef.current.splice(0, emojiPopupsRef.current.length - 28);
    }
  };

  useEffect(() => {
    // When toggling viewMode, snap Alexia and camera cleanly to the corresponding tile
    followingWalk.current = false;
    hoveredKeyRef.current = null;
    setHoveredCell(null);
    const target = activeLayout.cells.get(resolvedCellKey);
    if (target) {
      const ch = charRef.current;
      ch.gx = target.gx;
      ch.gy = target.gy;
      ch.segmentStart = { gx: target.gx, gy: target.gy };
      ch.segmentT = 1;
      ch.walkQueue = [];
      ch.cellKey = target.key;
      lastEmojiNodeIdRef.current = target.nodeId;
      const sp = gridToScreen(target.gx, target.gy);
      camRef.current.x = sp.x + HALF_W;
      camRef.current.y = sp.y + HALF_H;
      camRef.current.initialized = true;
    }
  }, [viewMode, mobile]);

  useEffect(() => {
    const target = activeLayout.cells.get(resolvedCellKey);
    if (!target) return;
    const ch = charRef.current;

    if (lastEmojiNodeIdRef.current === null) {
      lastEmojiNodeIdRef.current = target.nodeId;
    }

    if (!activeLayout.cells.has(ch.cellKey)) {
      ch.gx = target.gx;
      ch.gy = target.gy;
      ch.segmentStart = { gx: target.gx, gy: target.gy };
      ch.segmentT = 1;
      ch.walkQueue = [];
      ch.cellKey = target.key;
      lastEmojiNodeIdRef.current = target.nodeId;
      return;
    }

    if (ch.cellKey === target.key && ch.walkQueue.length === 0) return;

    const path = findWalkPath(activeLayout, ch.cellKey, target.key);
    if (path.length <= 1) {
      ch.gx = target.gx;
      ch.gy = target.gy;
      ch.segmentStart = { gx: target.gx, gy: target.gy };
      ch.segmentT = 1;
      ch.walkQueue = [];
      ch.cellKey = target.key;
      if (target.nodeId !== lastEmojiNodeIdRef.current) {
        lastEmojiNodeIdRef.current = target.nodeId;
        spawnEmojiBurst(target.gx, target.gy, evaluateBranchMood(target.nodeId, target.month));
      }
    } else {
      followingWalk.current = true;
      ch.walkQueue = path.slice(1);
      ch.segmentStart = { gx: ch.gx, gy: ch.gy };
      ch.segmentT = 0;
    }
  }, [resolvedCellKey, activeLayout]);

  const centerOnChar = () => {
    followingWalk.current = false;
    if (mobile && camRef.current.atMinimumZoom) {
      camRef.current.atMinimumZoom = false;
      camRef.current.zoom = 1;
    }
    const ch = charRef.current;
    const sp = gridToScreen(ch.gx, ch.gy);
    camRef.current.x = sp.x + HALF_W;
    camRef.current.y = sp.y + HALF_H;
  };

  const fitAll = () => {
    followingWalk.current = false;
    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    if (mobile) {
      camRef.current.atMinimumZoom = true;
      constrainCamera(camRef.current, rect, layoutRef.current);
      return;
    }
    let minX = Infinity,
      maxX = -Infinity,
      minY = Infinity,
      maxY = -Infinity;
    for (const c of layoutRef.current.cells.values()) {
      const p = gridToScreen(c.gx, c.gy);
      minX = Math.min(minX, p.x);
      maxX = Math.max(maxX, p.x + TILE_W);
      minY = Math.min(minY, p.y);
      maxY = Math.max(maxY, p.y + TILE_H);
    }
    if (!isFinite(minX)) return;
    const worldW = maxX - minX + 180;
    const worldH = maxY - minY + 180;
    camRef.current.zoom = Math.max(0.42, Math.min(1.35, Math.min(rect.width / worldW, rect.height / worldH)));
    camRef.current.x = (minX + maxX) / 2;
    camRef.current.y = (minY + maxY) / 2;
  };

  useEffect(() => {
    if (centerSignal > 0) centerOnChar();
  }, [centerSignal]);

  useEffect(() => {
    if (fitSignal > 0) fitAll();
  }, [fitSignal]);

  useEffect(() => {
    if (zoomSignal.seq > 0) {
      camRef.current.zoom = Math.max(0.35, Math.min(2.2, camRef.current.zoom * zoomSignal.delta));
    }
  }, [zoomSignal]);

  useEffect(() => {
    if (!atlas) return;
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    let rafId = 0;
    let lastTime = performance.now();

    const render = (now: number) => {
      const dt = Math.min(0.05, (now - lastTime) / 1000);
      lastTime = now;

      const dpr = window.devicePixelRatio || 1;
      const rect = canvas.getBoundingClientRect();
      if (!rect.width && !charRef.current.walkQueue.length) {
        rafId = requestAnimationFrame(render);
        return;
      }
      const targetW = Math.max(1, Math.floor(rect.width * dpr));
      const targetH = Math.max(1, Math.floor(rect.height * dpr));
      if (canvas.width !== targetW || canvas.height !== targetH) {
        canvas.width = targetW;
        canvas.height = targetH;
      }

      if (!camRef.current.initialized) {
        // Start focused on the bottom of the vertical path (t=0 climbing upward)
        const sp = gridToScreen(-2, -2);
        camRef.current.x = sp.x + HALF_W;
        camRef.current.y = sp.y + HALF_H;
        camRef.current.zoom = 0.92;
        camRef.current.initialized = true;
      }

      const ch = charRef.current;
      if (ch.walkQueue.length > 0) {
        const nextTile = ch.walkQueue[0];
        const speed = ch.walkQueue.length > 8 ? 14 : ch.walkQueue.length > 3 ? 9 : 6.2;
        ch.facing = directionBetween(ch.segmentStart, nextTile, layoutRef.current.viewMode);
        ch.segmentT += dt * speed;
        ch.animClock += dt * 10;

        if (ch.segmentT >= 1) {
          ch.gx = nextTile.gx;
          ch.gy = nextTile.gy;
          ch.cellKey = nextTile.key;
          ch.segmentStart = { gx: nextTile.gx, gy: nextTile.gy };
          ch.walkQueue.shift();
          ch.segmentT = ch.walkQueue.length > 0 ? 0 : 1;

          if (ch.walkQueue.length === 0) {
            if (nextTile.nodeId !== lastEmojiNodeIdRef.current) {
              lastEmojiNodeIdRef.current = nextTile.nodeId;
              spawnEmojiBurst(nextTile.gx, nextTile.gy, evaluateBranchMood(nextTile.nodeId, nextTile.month));
            }
            onArriveRef.current(nextTile);
          }
        } else {
          ch.gx = ch.segmentStart.gx + (nextTile.gx - ch.segmentStart.gx) * ch.segmentT;
          ch.gy = ch.segmentStart.gy + (nextTile.gy - ch.segmentStart.gy) * ch.segmentT;
        }
      } else {
        ch.animClock = 0;
      }

      // Keep easing towards the final position after the last walking segment.
      if (followingWalk.current && !pointers.current.size && rect.width && rect.height) {
        const camera = camRef.current;
        const p = gridToScreen(ch.gx, ch.gy);
        const target = { ...camera, x: p.x + HALF_W, y: p.y + HALF_H };
        if (mobile) {
          constrainCamera(target, rect, layoutRef.current);
        } else {
          // On desktop, follow only when the character approaches the edge.
          const padX = Math.min(140, rect.width * 0.2);
          const padTop = Math.min(110, rect.height * 0.18);
          const padBottom = Math.min(150, rect.height * 0.24);
          const slackX = (rect.width / 2 - padX) / camera.zoom;
          target.x = Math.max(target.x - slackX, Math.min(camera.x, target.x + slackX));
          target.y = Math.max(target.y - (rect.height / 2 - padBottom) / camera.zoom,
            Math.min(camera.y, target.y + (rect.height / 2 - padTop) / camera.zoom));
        }

        const dx = target.x - camera.x, dy = target.y - camera.y;
        const ease = 1 - Math.exp(-dt * (mobile ? 14 : 6));
        camera.x += dx * ease;
        camera.y += dy * ease;
        if (!ch.walkQueue.length && Math.hypot(dx, dy) * camera.zoom < 0.1) {
          followingWalk.current = false;
        }
      }

      // Sky backdrop (fresh azure gradient, no clouds)
      const isUbs = themeRef.current === "ubs";
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      const grad = ctx.createLinearGradient(0, 0, 0, rect.height);
      grad.addColorStop(0, "#4b8bc9");
      grad.addColorStop(0.55, "#83c0eb");
      grad.addColorStop(1, "#bfe2fa");
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, rect.width, rect.height);

      // Soft drifting pixel-art clouds
      const drift = (now / 65) % (rect.width + 240);
      for (let i = 0; i < 7; i++) {
        const cx = ((i * 230 + drift) % (rect.width + 220)) - 110;
        const cy = 28 + (i % 4) * 52;
        const cw = 56 + (i % 3) * 24;
        ctx.fillStyle = "rgba(255, 255, 255, 0.44)";
        ctx.fillRect(Math.round(cx), cy, cw, 14);
        ctx.fillRect(Math.round(cx + 12), cy - 8, cw - 24, 10);
        ctx.fillStyle = "rgba(220, 240, 255, 0.35)";
        ctx.fillRect(Math.round(cx + 6), cy + 12, cw - 12, 4);
      }

      const cam = camRef.current;
      if (mobile) constrainCamera(cam, rect, layoutRef.current);
      ctx.save();
      ctx.translate(rect.width / 2, rect.height / 2);
      ctx.scale(cam.zoom, cam.zoom);
      ctx.translate(-cam.x, -cam.y);
      ctx.imageSmoothingEnabled = false;

      const lay = layoutRef.current;
      const dec = decorRef.current;
      const { minDiag, maxDiag, minSpan, maxSpan } = lay.island;
      const curActiveId = activeIdRef.current;

      const viewMinX = cam.x - rect.width / (2 * cam.zoom) - TILE_W * 2;
      const viewMaxX = cam.x + rect.width / (2 * cam.zoom) + TILE_W * 2;
      const viewMinY = cam.y - rect.height / (2 * cam.zoom) - TILE_H * 3;
      const viewMaxY = cam.y + rect.height / (2 * cam.zoom) + TILE_H * 3;

      // Pass 1: Terrain tiles + zebra year bands + roads (vertical rounded OR oblique diamond)
      type BleedDraw = { x: number; y: number; bleeds: (typeof lay.bleeds extends Map<string, infer V> ? V : never) };
      type RoadDraw = { k: string; x: number; y: number; cell: PathCell };
      const bleedsToDraw: BleedDraw[] = [];
      const roadsToDraw: RoadDraw[] = [];
      const yrInterval = Math.max(1, Math.round(12 / lay.monthsPerTile));
      const zebraFill = isUbs ? "rgba(18, 22, 32, 0.095)" : "rgba(10, 28, 16, 0.14)";

      if (lay.viewMode === "vertical") {
        for (let diag = minDiag; diag <= maxDiag; diag++) {
          for (let span = minSpan; span <= maxSpan; span++) {
            if ((diag + span) % 2 !== 0) continue;
            const gx = (diag + span) >> 1;
            const gy = (diag - span) >> 1;
            const p = gridToScreen(gx, gy);
            if (p.x < viewMinX || p.x > viewMaxX || p.y < viewMinY || p.y > viewMaxY) continue;

            const k = cellKey(gx, gy);
            const cell = lay.cells.get(k);

            let borderTile: string | null = null;
            if (diag === minDiag && span === minSpan) borderTile = "corner_NW";
            else if (diag === minDiag && span === maxSpan) borderTile = "corner_NE";
            else if (diag === maxDiag && span === minSpan) borderTile = "corner_SW";
            else if (diag === maxDiag && span === maxSpan) borderTile = "corner_SE";
            else if (diag === minDiag) borderTile = "edge_N";
            else if (diag === maxDiag) borderTile = "edge_S";
            else if (span === minSpan) borderTile = "edge_W";
            else if (span === maxSpan) borderTile = "edge_E";

            const baseGroundName =
              borderTile ??
              (cell ? `grass_${hashTile(gx, gy)}` : (dec.groundOverrides.get(k) ?? `grass_${hashTile(gx, gy)}`));
            const grassImg = atlas[baseGroundName] ?? atlas["grass_0"];
            if (grassImg) ctx.drawImage(grassImg, p.x, p.y, TILE_W, TILE_H);

            if (!cell) {
              const cellBleeds = lay.bleeds.get(k);
              if (cellBleeds) bleedsToDraw.push({ x: p.x, y: p.y, bleeds: cellBleeds });
            } else {
              roadsToDraw.push({ k, x: p.x, y: p.y, cell });
            }
          }
        }

        // Horizontal year-zebra terrain bands spanning left edge -> right edge of rounded platform
        const islandLeftX = (minSpan + 1) * HALF_W;
        const islandRightX = (maxSpan + 1) * HALF_W;
        const islandTopY = (minDiag + 1) * HALF_H;
        const islandBottomY = (maxDiag + 1) * HALF_H;
        const iw = islandRightX - islandLeftX;
        const cr = ISLAND_CORNER_RADIUS;

        ctx.save();
        ctx.beginPath();
        ctx.moveTo(islandLeftX + cr, islandTopY);
        ctx.arcTo(islandRightX, islandTopY, islandRightX, islandBottomY, cr);
        ctx.arcTo(islandRightX, islandBottomY, islandLeftX, islandBottomY, cr);
        ctx.arcTo(islandLeftX, islandBottomY, islandLeftX, islandTopY, cr);
        ctx.arcTo(islandLeftX, islandTopY, islandRightX, islandTopY, cr);
        ctx.closePath();
        ctx.clip();

        const maxYears = Math.ceil((lay.totalSteps + 6) / yrInterval);
        ctx.fillStyle = zebraFill;

        for (let yearIdx = 1; yearIdx <= maxYears; yearIdx += 2) {
          const sStart = yearIdx * yrInterval;
          const bandTop = -(sStart + yrInterval - 1) * HALF_W;
          const bandBot = -(sStart - 1) * HALF_W;
          const top = Math.max(islandTopY, bandTop);
          const bot = Math.min(islandBottomY, bandBot);
          if (bot > top) {
            ctx.fillRect(islandLeftX, top, iw, bot - top);
          }
        }
        ctx.restore();
      } else {
        // Oblique diamond island pass with diagonal year-zebra terrain bands
        const { minGx, maxGx, minGy, maxGy } = lay.bounds;
        for (let gy = minGy; gy <= maxGy; gy++) {
          for (let gx = minGx; gx <= maxGx; gx++) {
            const p = gridToScreen(gx, gy);
            if (p.x < viewMinX || p.x > viewMaxX || p.y < viewMinY || p.y > viewMaxY) continue;
            const k = cellKey(gx, gy);
            const cell = lay.cells.get(k);

            const baseGroundName = cell
              ? `grass_${hashTile(gx, gy)}`
              : (dec.groundOverrides.get(k) ?? `grass_${hashTile(gx, gy)}`);
            const grassImg = atlas[baseGroundName] ?? atlas["grass_0"];
            if (grassImg) ctx.drawImage(grassImg, p.x, p.y, TILE_W, TILE_H);

            if (gy <= 0 && Math.floor(-gy / yrInterval) % 2 === 1) {
              ctx.save();
              ctx.beginPath();
              ctx.moveTo(p.x + HALF_W, p.y);
              ctx.lineTo(p.x + TILE_W, p.y + HALF_H);
              ctx.lineTo(p.x + HALF_W, p.y + HALF_H * 2);
              ctx.lineTo(p.x, p.y + HALF_H);
              ctx.closePath();
              ctx.fillStyle = zebraFill;
              ctx.fill();
              ctx.restore();
            }

            if (cell) roadsToDraw.push({ k, x: p.x, y: p.y, cell });
          }
        }
      }

      // Pass 1C: Bleeds, road ribbons, pixelated dots, signs & hover overlay on top of zebra ground
      for (const item of bleedsToDraw) {
        for (const bleed of item.bleeds) {
          const tinted = getTintedRibbon(atlas[bleed.sprite], bleed.liquidityT);
          if (tinted) ctx.drawImage(tinted, item.x, item.y, TILE_W, TILE_H);
        }
      }

      const fallbackRibbon = lay.viewMode === "vertical" ? "oroad_ribbon_o_NS" : "droad_ribbon_NE_SW";
      for (const item of roadsToDraw) {
        const { k, x, y, cell } = item;
        const roadImg = getTintedRibbon(atlas[cell.tileName] ?? atlas[fallbackRibbon], cell.liquidityT);
        if (roadImg) ctx.drawImage(roadImg, x, y, TILE_W, TILE_H);

        if (!cell.isConnector) {
          const isActive = cell.nodeId === curActiveId;
          ctx.save();
          ctx.fillStyle = cell.branchColor;
          ctx.globalAlpha = isActive ? 0.92 : 0.45;
          drawPixelCircle(ctx, x + HALF_W, y + HALF_H, isActive ? "lg" : "sm");
          ctx.restore();
        }

        if (cell.isStart && atlas["overlay_start"]) ctx.drawImage(atlas["overlay_start"], x, y, TILE_W, TILE_H);
        if (cell.isForkOrigin && atlas["overlay_fork_sign"])
          ctx.drawImage(atlas["overlay_fork_sign"], x, y, TILE_W, TILE_H);
        if (hoveredKeyRef.current === k) {
          ctx.save();
          ctx.beginPath();
          ctx.moveTo(x + HALF_W, y);
          ctx.lineTo(x + TILE_W, y + HALF_H);
          ctx.lineTo(x + HALF_W, y + HALF_H * 2);
          ctx.lineTo(x, y + HALF_H);
          ctx.closePath();
          ctx.fillStyle = "rgba(0, 0, 0, 0.42)";
          ctx.fill();
          ctx.restore();
        }
      }

      // Pass 2: 2.5D depth-sorted props (houses, trees, landmarks, lamps) + Alexia
      const charDepth = Math.round(ch.gx + ch.gy);
      let charDrawn = false;

      const drawCharacter = () => {
        const sp = gridToScreen(ch.gx, ch.gy);
        const stepFrame = ch.walkQueue.length > 0 ? Math.floor(ch.animClock) % 2 : 0;
        const sprite = atlas[`alexia_${ch.facing}_${stepFrame}`] ?? atlas["alexia_SE_0"];
        const bob = ch.walkQueue.length > 0 ? Math.abs(Math.sin(ch.animClock * Math.PI)) * -5 : Math.sin(now / 420) * 1.5;

        ctx.save();
        ctx.fillStyle = isUbs ? "rgba(230, 0, 0, 0.92)" : "rgba(255, 231, 112, 0.92)";
        drawPixelEllipseRing(ctx, sp.x + HALF_W, sp.y + HALF_H + 2, 9, 4, 2);
        ctx.restore();

        if (sprite) {
          ctx.drawImage(sprite, Math.round(sp.x + HALF_W - 24), Math.round(sp.y + HALF_H - 52 + bob), 48, 64);
        }

        // On a phone the stats panel floats above the avatar and follows it as the map moves.
        const hud = hudRef.current;
        if (mobile && hud) {
          const headX = (sp.x + HALF_W - cam.x) * cam.zoom + rect.width / 2;
          const headY = (sp.y + HALF_H - 56 - cam.y) * cam.zoom + rect.height / 2;
          const feetY = (sp.y + HALF_H + 14 - cam.y) * cam.zoom + rect.height / 2;
          const w = hud.offsetWidth, h = hud.offsetHeight;
          const x = Math.max(8, Math.min(rect.width - w - 8, headX - w / 2));
          const preferredY = headY - h - 8 >= 8 ? headY - h - 8 : feetY + 8;
          const y = Math.max(8, Math.min(rect.height - h - 8, preferredY));
          hud.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`;
        }
      };

      const goalLabels: { x: number; y: number; flags: GoalFlag[] }[] = [];
      const pass2MinDiag = lay.viewMode === "vertical" ? minDiag : lay.bounds.minGx + lay.bounds.minGy;
      const pass2MaxDiag = lay.viewMode === "vertical" ? maxDiag : lay.bounds.maxGx + lay.bounds.maxGy;
      const pass2MinSpan = lay.viewMode === "vertical" ? minSpan : lay.bounds.minGx - lay.bounds.maxGy;
      const pass2MaxSpan = lay.viewMode === "vertical" ? maxSpan : lay.bounds.maxGx - lay.bounds.minGy;
      for (let diag = pass2MinDiag; diag <= pass2MaxDiag; diag++) {
        for (let span = pass2MinSpan; span <= pass2MaxSpan; span++) {
          if ((diag + span) % 2 !== 0) continue;
          const gx = (diag + span) >> 1;
          const gy = (diag - span) >> 1;
          const k = cellKey(gx, gy);
          const cell = lay.cells.get(k);
          const propName = dec.props.get(k);
          const flagNode = cell && !cell.isConnector ? nodesRef.current[cell.nodeId] : undefined;
          const flags = flagNode && atlas["overlay_goal"]
            ? goalFlagsAt(flagNode, nodesRef.current, cell!.step, lay.monthsPerTile) : [];
          if (!propName && !flags.length) continue;
          const p = gridToScreen(gx, gy);
          if (p.x < viewMinX || p.x > viewMaxX || p.y < viewMinY || p.y > viewMaxY) continue;
          if (flags.length && atlas["overlay_goal"]) {
            // A faded flag is a goal that stays unlikely to the end of this road.
            ctx.save();
            if (!flags.some((flag) => flag.reached)) ctx.globalAlpha = 0.4;
            drawFlutteringGoalFlag(ctx, atlas["overlay_goal"], p.x, p.y, gx, now);
            ctx.restore();
            goalLabels.push({ x: p.x, y: p.y, flags });
          }
          if (propName) {
            const propImg = atlas[propName];
            if (propImg) drawLivingProp(ctx, propName, propImg, p.x, p.y, gx, gy, now, atlas["prop_cat_0"]);
          }
        }
        if (!charDrawn && diag >= charDepth) {
          drawCharacter();
          charDrawn = true;
        }
      }
      if (!charDrawn) drawCharacter();

      // Goal labels next to their flags, drawn after the scenery so nothing covers them
      for (const spot of goalLabels) {
        spot.flags.forEach((flag, row) => {
          const name = flag.name.length > 26 ? flag.name.slice(0, 25) + "…" : flag.name;
          const tag = flag.reached ? t().goals.flagReached(name) : t().goals.flagUnlikely(name, Math.round((flag.share ?? 0) * 100));
          ctx.save();
          ctx.font = "400 9px 'Silkscreen', 'JetBrains Mono', monospace";
          const boxW = Math.ceil(ctx.measureText(tag).width) + 22;
          // The flag sits in the tile's top-left corner (pole at x≈28, pennant at y≈8..20): hug its left side.
          const bx = Math.round(spot.x + 24 - boxW);
          const by = Math.round(spot.y + 5 - row * 21);
          if (!flag.reached) ctx.globalAlpha = 0.75;
          drawPixelBadgeBox(ctx, bx, by, boxW, 18, "#ffffff", flag.color);
          ctx.fillStyle = flag.color;
          drawPixelCircle(ctx, bx + 9, by + 9, "sm");
          ctx.fillStyle = "#111318";
          ctx.textBaseline = "middle";
          ctx.fillText(tag, bx + 16, by + 9);
          ctx.restore();
        });
      }

      // Floating Branch Signpost Badges
      for (const sp of lay.signposts) {
        if (mobile && lay.signposts.length === 1) continue;
        const isActive = sp.nodeId === curActiveId;
        const startPos = gridToScreen(sp.gx, sp.gy);
        const endPos = gridToScreen(sp.endGx, sp.endGy);

        ctx.save();
        ctx.font = "400 10px 'Silkscreen', 'JetBrains Mono', monospace";
        const tag = `${sp.label}`;
        const tw = ctx.measureText(tag).width;
        const boxW = Math.ceil(tw) + 24;
        const boxH = 20;
        const bx = Math.round(startPos.x + HALF_W - boxW / 2);
        const by = Math.round(startPos.y - 16);

        drawPixelBadgeBox(ctx, bx, by, boxW, boxH, "#ffffff", isActive ? "#e60000" : "#111318");

        ctx.fillStyle = sp.color;
        drawPixelCircle(ctx, bx + 10, by + 10, "md");

        ctx.fillStyle = "#111318";
        ctx.textBaseline = "middle";
        ctx.fillText(tag, bx + 18, by + 10);

        const endTag = `${t().map.netWorthShort} ${fmtChf(sp.closingNetWorth)}${sp.hasBreach ? " !" : ""}`;
        ctx.font = "400 9px 'Silkscreen', 'JetBrains Mono', monospace";
        const ew = ctx.measureText(endTag).width;
        const endW = Math.ceil(ew) + 22;
        const endH = 18;
        const ex = Math.round(endPos.x + HALF_W - endW / 2);
        const ey = Math.round(endPos.y - 14);
        drawPixelBadgeBox(ctx, ex, ey, endW, endH, "#ffffff", sp.hasBreach ? "#e60000" : "#111318");
        ctx.fillStyle = sp.hasBreach ? "#e60000" : sp.color;
        drawPixelCircle(ctx, ex + 9, ey + 9, "sm");
        ctx.fillStyle = sp.hasBreach ? "#b91c1c" : "#111318";
        ctx.fillText(endTag, ex + 16, ey + 9);
        ctx.restore();
      }

      // Pixelated mood emoji popups (happy in positive, sad in negative)
      if (emojiPopupsRef.current.length > 0) {
        const alive: EmojiPopup[] = [];
        for (const p of emojiPopupsRef.current) {
          p.age += dt;
          if (p.age >= p.duration) continue;
          alive.push(p);
          if (p.age < 0) continue;

          if (p.mood === "happy") {
            p.vy *= Math.exp(-dt * 1.4);
          } else {
            p.vy += dt * 76;
          }
          p.x += p.vx * dt + Math.sin(p.age * 7 + p.phase) * (p.mood === "happy" ? 10 : 5) * dt;
          p.y += p.vy * dt;

          const tNorm = p.age / p.duration;
          const alpha = tNorm < 0.15 ? tNorm / 0.15 : tNorm > 0.65 ? Math.max(0, (1 - tNorm) / 0.35) : 1;
          const popScale = tNorm < 0.12 ? 1 + (1 - tNorm / 0.12) * 0.28 : 1;
          const drawSize = Math.round(28 * popScale);
          const emojiCanvas = getPixelEmojiSprite(p.mood, p.variantIdx);

          ctx.save();
          ctx.globalAlpha = alpha;
          ctx.imageSmoothingEnabled = false;
          ctx.drawImage(
            emojiCanvas,
            Math.round(p.x - drawSize / 2),
            Math.round(p.y - drawSize / 2),
            drawSize,
            drawSize
          );
          ctx.restore();
        }
        emojiPopupsRef.current = alive;
      }

      ctx.restore();

      // Subtle drifting sunlit pollen/wind motes over the viewport
      ctx.save();
      for (let i = 0; i < 10; i++) {
        const px = ((i * 197 + now * (0.018 + (i % 3) * 0.006)) % (rect.width + 40)) - 20;
        const py = ((i * 131 + Math.sin(now / 1200 + i * 1.7) * 26) % Math.max(120, rect.height - 90)) + 24;
        const alpha = 0.28 + 0.2 * Math.sin(now / 700 + i * 2.1);
        ctx.fillStyle = `rgba(255, 252, 235, ${alpha.toFixed(3)})`;
        ctx.fillRect(Math.round(px), Math.round(py), 2, 2);
      }
      ctx.restore();

      if (mobile) {
        // The vertical axis is time. Keep its year labels legible at every zoom.
        ctx.font = "600 11px Inter, sans-serif";
        ctx.textBaseline = "middle";
        for (let step = 0; step < lay.totalSteps; step += 12 / lay.monthsPerTile) {
          const y = Math.round((HALF_H - step * 2 * HALF_H - cam.y) * cam.zoom + rect.height / 2);
          if (y < 65 || y > rect.height - 25) continue;
          ctx.fillStyle = "#fffefa";
          ctx.fillRect(0, y - 10, 46, 20);
          ctx.fillStyle = "#505a52";
          ctx.fillRect(0, y - 1, 5, 2);
          ctx.fillText(monthName(step * lay.monthsPerTile).slice(-4), 10, y);
        }
      }
      rafId = requestAnimationFrame(render);
    };

    rafId = requestAnimationFrame(render);
    return () => cancelAnimationFrame(rafId);
  }, [atlas, mobile]);

  const eventToGrid = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    if (!canvas) return null;
    const rect = canvas.getBoundingClientRect();
    const cam = camRef.current;
    const worldX = (e.clientX - rect.left - rect.width / 2) / cam.zoom + cam.x;
    const worldY = (e.clientY - rect.top - rect.height / 2) / cam.zoom + cam.y;
    return screenToGrid(worldX, worldY);
  };

  const clearHover = () => {
    hoveredKeyRef.current = null;
    setHoveredCell(null);
  };

  const handlePointerDown = (e: React.PointerEvent<HTMLCanvasElement>) => {
    if (e.button !== 0) return;
    const point = { x: e.clientX, y: e.clientY };
    pointers.current.set(e.pointerId, point);
    tapStart.current = pointers.current.size === 1 ? point : null;
    e.currentTarget.setPointerCapture(e.pointerId);
    clearHover();
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const active = pointers.current;
    const previous = active.get(e.pointerId);
    if (!previous) {
      if (e.pointerType !== "mouse") return;
      const grid = eventToGrid(e);
      const cell = grid && layoutRef.current.cells.get(cellKey(grid.gx, grid.gy));
      hoveredKeyRef.current = cell?.key ?? null;
      setHoveredCell(cell ?? null);
      return;
    }

    const x = e.clientX, y = e.clientY;
    const start = tapStart.current;
    if (start && Math.hypot(x - start.x, y - start.y) < 5) return;
    tapStart.current = null;
    followingWalk.current = false;
    const cam = camRef.current;
    if (active.size === 1) {
      cam.x -= (x - previous.x) / cam.zoom;
      cam.y -= (y - previous.y) / cam.zoom;
    } else if (active.size === 2) {
      const other = [...active.entries()].find(([id]) => id !== e.pointerId)![1];
      const before = Math.hypot(previous.x - other.x, previous.y - other.y);
      const after = Math.hypot(x - other.x, y - other.y);
      if (before > 0 && after > 0) {
        const rect = e.currentTarget.getBoundingClientRect();
        const cx = rect.left + rect.width / 2, cy = rect.top + rect.height / 2;
        const zoom = limitZoom(cam.zoom * after / before, mobile, rect, layoutRef.current);
        cam.atMinimumZoom = false;
        // Keep the world point between the fingers under their new midpoint.
        cam.x += ((previous.x + other.x) / 2 - cx) / cam.zoom - ((x + other.x) / 2 - cx) / zoom;
        cam.y += ((previous.y + other.y) / 2 - cy) / cam.zoom - ((y + other.y) / 2 - cy) / zoom;
        cam.zoom = zoom;
      }
    }
    if (mobile) constrainCamera(cam, e.currentTarget.getBoundingClientRect(), layoutRef.current);
    active.set(e.pointerId, { x, y });
  };

  const cancelPointer = (e: React.PointerEvent<HTMLCanvasElement>) => {
    if (pointers.current.delete(e.pointerId)) tapStart.current = null;
  };

  const handlePointerUp = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const start = tapStart.current;
    if (!pointers.current.delete(e.pointerId)) return;
    tapStart.current = null;
    if (!start || Math.hypot(e.clientX - start.x, e.clientY - start.y) >= 5) return;

    const g = eventToGrid(e);
    if (!g) return;
    const k = cellKey(g.gx, g.gy);
    const cell = layoutRef.current.cells.get(k);
    if (mobile) {
      // On a phone there is no hover: tapping the avatar (its sprite or its tile) opens and closes the stats.
      const canvas = canvasRef.current!;
      const rect = canvas.getBoundingClientRect();
      const cam = camRef.current;
      const worldX = (e.clientX - rect.left - rect.width / 2) / cam.zoom + cam.x;
      const worldY = (e.clientY - rect.top - rect.height / 2) / cam.zoom + cam.y;
      const at = gridToScreen(charRef.current.gx, charRef.current.gy);
      const onSprite = Math.abs(worldX - (at.x + HALF_W)) <= 28 && worldY >= at.y + HALF_H - 56 && worldY <= at.y + HALF_H + 14;
      if (onSprite || cell?.key === charRef.current.cellKey) {
        setStatsOpen((open) => !open);
        return;
      }
      setStatsOpen(false);
    }
    if (cell) {
      const ch = charRef.current;
      const path = findWalkPath(layoutRef.current, ch.cellKey, cell.key);
      if (path.length > 1) {
        followingWalk.current = true;
        ch.walkQueue = path.slice(1);
        ch.segmentStart = { gx: ch.gx, gy: ch.gy };
        ch.segmentT = 0;
      } else {
        onArriveRef.current(cell);
      }
    }
  };

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const wheel = (event: WheelEvent) => {
      if (!event.deltaY) return;
      event.preventDefault();
      followingWalk.current = false;
      const rect = canvas.getBoundingClientRect();
      const cam = camRef.current;
      cam.atMinimumZoom = false;
      cam.zoom = limitZoom(cam.zoom * (event.deltaY < 0 ? 1.1 : 0.91), mobile, rect, layoutRef.current);
      if (mobile) constrainCamera(cam, rect, layoutRef.current);
    };
    canvas.addEventListener("wheel", wheel, { passive: false });
    return () => canvas.removeEventListener("wheel", wheel);
  }, [mobile]);

  // The stats panel follows the avatar; hovering a tile previews that tile instead.
  const shownCell = hoveredCell ?? activeLayout.cells.get(resolvedCellKey) ?? null;
  const shownNode = shownCell ? nodes[shownCell.nodeId] : null;
  const shownFlags: GoalFlag[] = shownNode && shownCell && !shownCell.isConnector
    ? goalFlagsAt(shownNode, nodes, shownCell.step, layout.monthsPerTile) : [];
  const hs = shownNode?.res.series;
  const hm = shownCell && hs ? Math.min(hoveredCell ? shownCell.month : currentMonth, hs.month.length - 1) : 0;
  // Same numbers as the State panel: the middle half of the simulated futures. Until they are simulated,
  // the central future stands in.
  const bands = useBands(shownNode?.res);
  const failShare = useUnsustainableShare(shownNode?.res);
  const failFrom = monthIndex(shownNode?.res.unsustainable_from);
  const whole = numberFormat({ maximumFractionDigits: 0 });
  function hudAmount(key: "net_worth" | "cash" | "debt" | "balance", central: number) {
    const band = bands?.[key];
    const [low, high] = band ? bounds(band, Math.min(hm, band.p25.length - 1)) : [central, central];
    const format = (value: number) => whole.format(Math.round(value) || 0).replace(/^-/, "−");
    const from = format(low), to = format(high);
    return { text: from === to ? from : tr.common.range(from, to), negative: high < 0 };
  }

  return (
    <div className="iso-stage">
      <div className="iso-view-switch" role="group" aria-label={tr.map.view}>
        <button
          type="button"
          className={viewMode === "vertical" ? "active" : ""}
          aria-pressed={viewMode === "vertical"}
          onClick={() => setViewMode("vertical")}
        >
          {tr.map.vertical}
        </button>
        <button
          type="button"
          className={viewMode === "oblique" ? "active" : ""}
          aria-pressed={viewMode === "oblique"}
          onClick={() => setViewMode("oblique")}
        >
          {tr.map.oblique}
        </button>
      </div>

      {mobile && <button type="button" className="map-center map-fit" aria-label={tr.map.fit} title={tr.map.fit} onClick={fitAll}>
        <Maximize size={20} aria-hidden="true" />
      </button>}
      <button type="button" className="map-center" aria-label={tr.map.center} title={tr.map.center} onClick={centerOnChar}>
        <LocateFixed size={20} aria-hidden="true" />
      </button>

      <canvas
        ref={canvasRef}
        className="iso-canvas"
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onPointerCancel={cancelPointer}
        onLostPointerCapture={cancelPointer}
        onPointerLeave={clearHover}
      />

      {!atlas && <div className="iso-loading">{tr.map.loading}</div>}

      {(!mobile || statsOpen) && shownCell && shownNode && hs && (
        <div className="iso-hud" aria-live="off" ref={hudRef}>
          <header className="hud-heading">
            <span className="hud-branch"><i aria-hidden="true" style={{ backgroundColor: shownCell.branchColor }} />{shownCell.branchLabel}</span>
            <time dateTime={hs.month[hm]}>{monthName(hm)}</time>
          </header>
          <p className="hud-basis">{bands ? tr.map.middleHalf : tr.map.centralScenario} · CHF</p>
          <dl className="hud-metrics">
            {([
              ["net_worth", tr.common.netWorth, hs.net_worth[hm]],
              ["cash", tr.map.cash, hs.cash[hm]],
              ["debt", tr.common.debt, hs.debt[hm]],
              ["balance", tr.finances.balance, hs.income_net[hm] - hs.expenses[hm]],
            ] as const).map(([key, label, amount]) => {
              const value = hudAmount(key, amount);
              return <div key={key}>
                <dt>{label}</dt>
                <dd className={value.negative ? "hud-negative" : undefined}>{value.text}</dd>
              </div>;
            })}
          </dl>
          {(shownFlags.length > 0 || shownCell.hasBreach || shownCell.inOverdraft) && (
            <ul className="hud-notices">
              {shownFlags.map(flag => <li key={flag.name}>
                <Flag size={14} aria-hidden="true" />
                <span>{flag.reached ? tr.map.goal(flag.name) : tr.goals.unlikely(flag.name)}
                  {flag.share !== undefined && <> · {tr.goals.inFutures(Math.round(flag.share * 100))}</>}</span>
              </li>)}
              {shownCell.hasBreach && <li className="hud-risk"><TriangleAlert size={14} aria-hidden="true" />
                <span>{failFrom === null ? tr.map.shortfall : tr.map.notHolding(monthName(failFrom))}
                  {failShare !== undefined && <> · {tr.goals.inFutures(Math.round(failShare * 100))}</>}</span>
              </li>}
              {shownCell.inOverdraft && <li><Info size={14} aria-hidden="true" /><span>{tr.map.overdraft}</span></li>}
            </ul>
          )}
          {hoveredCell && <p className="hud-hint">{tr.map.walkHint}</p>}
        </div>
      )}
    </div>
  );
};
