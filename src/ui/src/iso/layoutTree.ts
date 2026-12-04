/**
 * Orthogonal Vertical Isometric 2D Scenario-Tree Layout & Walkable Tile Graph.
 *
 * Vertical Timeline Axis:
 *   Lane L, step s => gx = L - s, gy = -L - s
 *   Screen coordinates: x = L * 128px, y = -s * 64px
 *   - Main timelines climb STRAIGHT UPWARD (S -> N) from bottom (t=0) to top (t=10y).
 *   - Branches split STRAIGHT HORIZONTALLY (W or E) at 90 degrees on the exact forkStep,
 *     then turn 90 degrees straight UP along their own parallel vertical lane.
 */

import type { BranchNode } from "../connector/engine";
import { statsOf } from "../connector/engine";
import { monthIndex } from "../connector/twin";

export const TILE_W = 128;
export const TILE_H = 96;
export const HALF_W = 64;
export const HALF_H = 32;

export type Facing = "NE" | "SE" | "SW" | "NW";
export type IsoViewMode = "vertical" | "oblique";

export interface BleedOverlay {
  sprite: string;
  liquidityT: number;
}

export interface PathCell {
  key: string;
  gx: number;
  gy: number;
  nodeId: string;
  step: number;
  month: number;
  isConnector: boolean;
  isStart: boolean;
  isForkOrigin: boolean;
  isEndpoint: boolean;
  /** The plan has run out of money here: the credit limit is reached and bills go unpaid. */
  hasBreach: boolean;
  /** Living on the overdraft here, still within the credit limit: the plan holds. */
  inOverdraft: boolean;
  cash: number;
  liquidityT: number;
  branchColor: string;
  branchLabel: string;
  tileName: string;
  neighbors: string[];
}

export interface BranchSignpost {
  nodeId: string;
  label: string;
  city: string;
  color: string;
  gx: number;
  gy: number;
  endGx: number;
  endGy: number;
  closingNetWorth: number;
  minCash: number;
  hasBreach: boolean;
}

export interface IsoWorldLayout {
  viewMode: IsoViewMode;
  cells: Map<string, PathCell>;
  bleeds: Map<string, BleedOverlay[]>;
  nodeStepToKey: Map<string, string>;
  signposts: BranchSignpost[];
  island: { minDiag: number; maxDiag: number; minSpan: number; maxSpan: number };
  bounds: { minGx: number; maxGx: number; minGy: number; maxGy: number };
  monthsPerTile: number;
  totalSteps: number;
  refCash: number;
}

export function cellKey(gx: number, gy: number): string {
  return `${gx},${gy}`;
}

export function laneStepToGrid(lane: number, step: number): { gx: number; gy: number } {
  return { gx: lane - step, gy: -lane - step };
}

export function gridToScreen(gx: number, gy: number): { x: number; y: number } {
  return {
    x: (gx - gy) * HALF_W,
    y: (gx + gy) * HALF_H,
  };
}

export function screenToGrid(worldX: number, worldY: number): { gx: number; gy: number } {
  const dx = worldX - HALF_W;
  const dy = worldY;
  const gx = Math.floor((dx / HALF_W + dy / HALF_H) / 2);
  const gy = Math.floor((dy / HALF_H - dx / HALF_W) / 2);
  return { gx, gy };
}

export function directionBetween(
  from: { gx: number; gy: number },
  to: { gx: number; gy: number },
  viewMode: IsoViewMode = "vertical"
): Facing {
  const dx = to.gx - from.gx;
  const dy = to.gy - from.gy;
  if (viewMode === "vertical") {
    if (dx < 0 && dy < 0) return "NE"; // straight up (N)
    if (dx > 0 && dy > 0) return "SE"; // straight down (S)
    if (dx > 0 && dy < 0) return "SE"; // straight right (E)
    if (dx < 0 && dy > 0) return "SW"; // straight left (W)
  }
  if (dy < 0) return "NE";
  if (dy > 0) return "SW";
  if (dx > 0) return "SE";
  return "NW";
}

function classifyLiquidityT(cash: number, refCash: number, hasBreach: boolean, inOverdraft: boolean): number {
  if (hasBreach || inOverdraft || cash <= 0 || refCash <= 0) return 0;
  const norm = Math.min(1, cash / refCash);
  return Math.pow(norm, 0.58);
}

const STRAIGHT_VARIANT_COUNT = 12;

/** Resolve exact orthogonal (N, E, S, W) road-ribbon sprite name with non-repeating organic variants. */
function resolveOrthoTileName(
  n: boolean,
  e: boolean,
  s: boolean,
  w: boolean,
  gx: number,
  gy: number,
  recentVariants: number[]
): string {
  const mask = (n ? 1 : 0) | (e ? 2 : 0) | (s ? 4 : 0) | (w ? 8 : 0);
  const shapes: Record<number, string> = {
    1: "o_cap_S", // N neighbor only -> bottom start
    4: "o_cap_N", // S neighbor only -> top end
    2: "o_cap_W", // E neighbor only
    8: "o_cap_E", // W neighbor only
    5: "o_NS",
    10: "o_EW",
    3: "o_NE",
    9: "o_NW",
    6: "o_SE",
    12: "o_SW",
    7: "o_NSE",
    13: "o_NSW",
    11: "o_NEW",
    14: "o_SEW",
    15: "o_NSEW",
  };
  const shape = shapes[mask] ?? "o_NS";
  if (shape === "o_NS" || shape === "o_EW") {
    let h = Math.imul(gx ^ 0x9e3779b9, 73856093) ^ Math.imul(gy, 19349663) ^ Math.imul(gx - gy, 83492791);
    h = Math.imul(h ^ (h >>> 13), 1274126177);
    let v = ((h ^ (h >>> 16)) >>> 0) % STRAIGHT_VARIANT_COUNT;
    for (let attempt = 0; attempt < STRAIGHT_VARIANT_COUNT && recentVariants.includes(v); attempt++) {
      v = (v + 1 + (attempt & 1)) % STRAIGHT_VARIANT_COUNT;
    }
    recentVariants.push(v);
    if (recentVariants.length > 4) recentVariants.shift();
    return `oroad_ribbon_${shape}_${v}`;
  }
  return `oroad_ribbon_${shape}`;
}

const DIAG_VARIANT_COUNT = 8;

function resolveDiagTileName(
  ne: boolean,
  se: boolean,
  sw: boolean,
  nw: boolean,
  gx: number,
  gy: number,
  recentVariants: number[]
): string {
  const mask = (ne ? 1 : 0) | (se ? 2 : 0) | (sw ? 4 : 0) | (nw ? 8 : 0);
  const shapes: Record<number, string> = {
    1: "cap_NE",
    2: "cap_SE",
    4: "cap_SW",
    8: "cap_NW",
    5: "NE_SW",
    10: "NW_SE",
    3: "corner_NE_SE",
    6: "corner_SE_SW",
    12: "corner_SW_NW",
    9: "corner_NW_NE",
    7: "T_noNW",
    14: "T_noNE",
    13: "T_noSE",
    11: "T_noSW",
    15: "cross",
  };
  const shape = shapes[mask] ?? "cap_NE";
  if (shape === "NE_SW" || shape === "NW_SE") {
    let h = Math.imul(gx ^ 0x9e3779b9, 73856093) ^ Math.imul(gy, 19349663) ^ Math.imul(gx - gy, 83492791);
    h = Math.imul(h ^ (h >>> 13), 1274126177);
    let v = ((h ^ (h >>> 16)) >>> 0) % DIAG_VARIANT_COUNT;
    for (let attempt = 0; attempt < DIAG_VARIANT_COUNT && recentVariants.includes(v); attempt++) {
      v = (v + 1 + (attempt & 1)) % DIAG_VARIANT_COUNT;
    }
    recentVariants.push(v);
    if (recentVariants.length > 4) recentVariants.shift();
    return `droad_ribbon_${shape}_${v}`;
  }
  return `droad_ribbon_${shape}`;
}

export function buildIsoLayout(
  nodes: Record<string, BranchNode>,
  rootId: string,
  horizon: number,
  monthsPerTile = 6,
  viewMode: IsoViewMode = "vertical"
): IsoWorldLayout {
  const stepToGrid = (lane: number, step: number) =>
    viewMode === "vertical" ? laneStepToGrid(lane, step) : { gx: lane, gy: -step };
  const totalSteps = Math.max(3, Math.ceil(horizon / monthsPerTile));

  let maxTreeCash = 0;
  for (const nd of Object.values(nodes)) {
    for (const c of nd.res.series.cash) {
      if (c > maxTreeCash) maxTreeCash = c;
    }
  }
  const refCash = Math.max(40_000, Math.min(300_000, maxTreeCash * 0.9));

  const childrenMap = new Map<string, BranchNode[]>();
  Object.values(nodes).forEach((nd) => {
    if (nd.parentId) {
      const arr = childrenMap.get(nd.parentId) ?? [];
      arr.push(nd);
      childrenMap.set(nd.parentId, arr);
    }
  });

  // Planar Tidy-Tree lane allocation (spacing = 2 => 256px horizontal lane pitch)
  const LANE_SPACING = 2;
  const lanes = new Map<string, number>();
  lanes.set(rootId, 0);

  const sideChoice = new Map<string, -1 | 1>();
  let globalAlt: -1 | 1 = -1;

  const assignSubtree = (nodeId: string, baseLane: number, forcedSide?: -1 | 1): { minL: number; maxL: number } => {
    lanes.set(nodeId, baseLane);
    let minL = baseLane;
    let maxL = baseLane;

    const kids = [...(childrenMap.get(nodeId) ?? [])].sort((a, b) => a.forkMonth - b.forkMonth);
    const leftKids: BranchNode[] = [];
    const rightKids: BranchNode[] = [];

    for (const k of kids) {
      let side = sideChoice.get(k.id);
      if (!side) {
        if (forcedSide) side = forcedSide;
        else if (baseLane < 0) side = -1;
        else if (baseLane > 0) side = 1;
        else {
          side = globalAlt;
          globalAlt = globalAlt === -1 ? 1 : -1;
        }
        sideChoice.set(k.id, side);
      }
      if (side === -1) leftKids.push(k);
      else rightKids.push(k);
    }

    // Earlier forks get OUTER lanes, later forks get INNER lanes => zero horizontal/vertical crossings!
    let cursorR = baseLane + LANE_SPACING;
    for (let i = rightKids.length - 1; i >= 0; i--) {
      const bounds = assignSubtree(rightKids[i].id, cursorR, 1);
      maxL = Math.max(maxL, bounds.maxL);
      cursorR = bounds.maxL + LANE_SPACING;
    }

    let cursorL = baseLane - LANE_SPACING;
    for (let i = leftKids.length - 1; i >= 0; i--) {
      const bounds = assignSubtree(leftKids[i].id, cursorL, -1);
      minL = Math.min(minL, bounds.minL);
      cursorL = bounds.minL - LANE_SPACING;
    }

    return { minL, maxL };
  };

  assignSubtree(rootId, 0);

  const cells = new Map<string, PathCell>();
  const nodeStepToKey = new Map<string, string>();
  const edges = new Map<string, Set<string>>();

  const addEdge = (a: string, b: string) => {
    if (a === b) return;
    if (!edges.has(a)) edges.set(a, new Set());
    if (!edges.has(b)) edges.set(b, new Set());
    edges.get(a)!.add(b);
    edges.get(b)!.add(a);
  };

  const ensureCell = (
    gx: number,
    gy: number,
    node: BranchNode,
    step: number,
    isConnector: boolean
  ): PathCell => {
    const k = cellKey(gx, gy);
    const existing = cells.get(k);
    if (existing) return existing;

    const s = node.res.series;
    const len = s.month.length;
    const monthStart = Math.min(len - 1, step * monthsPerTile);
    const monthEnd = Math.min(len - 1, (step + 1) * monthsPerTile - 1);

    // Two different things: using the overdraft (the plan still holds) and running out of money.
    let hasBreach = false;
    let inOverdraft = false;
    for (let m = monthStart; m <= monthEnd; m++) {
      if (s.shortfall[m] > 0.5 || s.cash[m] < 0) hasBreach = true;
      else if (s.critical[m]) inOverdraft = true;
    }
    inOverdraft = inOverdraft && !hasBreach;

    const cash = s.cash[monthEnd] ?? s.cash[monthStart] ?? 0;
    const liquidityT = classifyLiquidityT(cash, refCash, hasBreach, inOverdraft);

    const cell: PathCell = {
      key: k,
      gx,
      gy,
      nodeId: node.id,
      step,
      month: monthStart,
      isConnector,
      isStart: node.id === rootId && step === 0 && !isConnector,
      isForkOrigin: false,
      isEndpoint: step === totalSteps - 1 && !isConnector,
      hasBreach: !isConnector && hasBreach,
      inOverdraft: !isConnector && inOverdraft,
      cash,
      liquidityT,
      branchColor: node.colorHex,
      branchLabel: node.label,
      tileName: "oroad_ribbon_o_NS",
      neighbors: [],
    };
    cells.set(k, cell);
    return cell;
  };

  const signposts: BranchSignpost[] = [];

  const orderedNodes: BranchNode[] = [];
  const bfs: string[] = [rootId];
  while (bfs.length > 0) {
    const id = bfs.shift()!;
    const nd = nodes[id];
    if (!nd) continue;
    orderedNodes.push(nd);
    for (const kid of childrenMap.get(id) ?? []) {
      bfs.push(kid.id);
    }
  }

  for (const node of orderedNodes) {
    const lane = lanes.get(node.id) ?? 0;
    const forkStep = Math.min(totalSteps - 1, Math.floor(node.forkMonth / monthsPerTile));

    if (node.parentId && lanes.has(node.parentId)) {
      const pLane = lanes.get(node.parentId)!;
      const originPos = stepToGrid(pLane, forkStep);
      const originKey = cellKey(originPos.gx, originPos.gy);
      const originCell = cells.get(originKey);
      if (originCell) originCell.isForkOrigin = true;

      // Lay straight connector road at the exact forkStep from pLane -> lane
      const dir = lane > pLane ? 1 : -1;
      let prevKey = originKey;
      for (let l = pLane + dir; dir > 0 ? l <= lane : l >= lane; l += dir) {
        const isLanding = l === lane;
        const pos = stepToGrid(l, forkStep);
        const c = ensureCell(pos.gx, pos.gy, node, forkStep, !isLanding);
        addEdge(prevKey, c.key);
        prevKey = c.key;
        if (isLanding) {
          nodeStepToKey.set(`${node.id}:${forkStep}`, c.key);
        }
      }
    }

    // Climb along the branch lane from forkStep .. totalSteps - 1
    let prevKey: string | null = nodeStepToKey.get(`${node.id}:${forkStep}`) ?? null;
    for (let s = forkStep; s < totalSteps; s++) {
      const pos = stepToGrid(lane, s);
      const c = ensureCell(pos.gx, pos.gy, node, s, false);
      nodeStepToKey.set(`${node.id}:${s}`, c.key);
      if (prevKey && prevKey !== c.key) {
        addEdge(prevKey, c.key);
      }
      prevKey = c.key;
    }

    const st = statsOf(node.res);
    const startPos = stepToGrid(lane, forkStep);
    const endPos = stepToGrid(lane, totalSteps - 1);
    signposts.push({
      nodeId: node.id,
      label: node.label,
      city: node.city,
      color: node.colorHex,
      gx: startPos.gx,
      gy: startPos.gy,
      endGx: endPos.gx,
      endGy: endPos.gy,
      closingNetWorth: st.closingNw,
      minCash: st.minCash,
      hasBreach: !node.res.sustainable,
    });
  }

  // Resolve 4-way orthogonal road ribbons + N/S/E/W liquidity-matched shoulder bleeds
  const bleeds = new Map<string, BleedOverlay[]>();
  const pushBleed = (gx: number, gy: number, sprite: string, liquidityT: number) => {
    const k = cellKey(gx, gy);
    if (cells.has(k)) return;
    const arr = bleeds.get(k) ?? [];
    arr.push({ sprite, liquidityT });
    bleeds.set(k, arr);
  };

  const recentByNode = new Map<string, number[]>();

  let minDiag = 0,
    maxDiag = 0,
    minSpan = 0,
    maxSpan = 0,
    minGx = 0,
    maxGx = 0,
    minGy = 0,
    maxGy = 0;

  for (const cell of cells.values()) {
    const diag = cell.gx + cell.gy;
    const span = cell.gx - cell.gy;
    minDiag = Math.min(minDiag, diag);
    maxDiag = Math.max(maxDiag, diag);
    minSpan = Math.min(minSpan, span);
    maxSpan = Math.max(maxSpan, span);
    minGx = Math.min(minGx, cell.gx);
    maxGx = Math.max(maxGx, cell.gx);
    minGy = Math.min(minGy, cell.gy);
    maxGy = Math.max(maxGy, cell.gy);

    const adj = edges.get(cell.key) ?? new Set<string>();
    cell.neighbors = Array.from(adj);

    let recent = recentByNode.get(cell.nodeId);
    if (!recent) {
      recent = [];
      recentByNode.set(cell.nodeId, recent);
    }

    if (viewMode === "vertical") {
      const n = adj.has(cellKey(cell.gx - 1, cell.gy - 1));
      const s = adj.has(cellKey(cell.gx + 1, cell.gy + 1));
      const e = adj.has(cellKey(cell.gx + 1, cell.gy - 1));
      const w = adj.has(cellKey(cell.gx - 1, cell.gy + 1));

      cell.tileName = resolveOrthoTileName(n, e, s, w, cell.gx, cell.gy, recent);

      if (n) {
        pushBleed(cell.gx - 1, cell.gy, "vbleed_ribbon_N_left", cell.liquidityT);
        pushBleed(cell.gx, cell.gy - 1, "vbleed_ribbon_N_right", cell.liquidityT);
      }
      if (s) {
        pushBleed(cell.gx, cell.gy + 1, "vbleed_ribbon_S_left", cell.liquidityT);
        pushBleed(cell.gx + 1, cell.gy, "vbleed_ribbon_S_right", cell.liquidityT);
      }
      if (e) {
        pushBleed(cell.gx, cell.gy - 1, "hbleed_ribbon_E_top", cell.liquidityT);
        pushBleed(cell.gx + 1, cell.gy, "hbleed_ribbon_E_bot", cell.liquidityT);
      }
      if (w) {
        pushBleed(cell.gx - 1, cell.gy, "hbleed_ribbon_W_top", cell.liquidityT);
        pushBleed(cell.gx, cell.gy + 1, "hbleed_ribbon_W_bot", cell.liquidityT);
      }
    } else {
      const ne = adj.has(cellKey(cell.gx, cell.gy - 1));
      const se = adj.has(cellKey(cell.gx + 1, cell.gy));
      const sw = adj.has(cellKey(cell.gx, cell.gy + 1));
      const nw = adj.has(cellKey(cell.gx - 1, cell.gy));

      cell.tileName = resolveDiagTileName(ne, se, sw, nw, cell.gx, cell.gy, recent);
    }
  }

  const floorEven = (n: number) => (n % 2 === 0 ? n : n - 1);
  const ceilEven = (n: number) => (n % 2 === 0 ? n : n + 1);

  return {
    viewMode,
    cells,
    bleeds,
    nodeStepToKey,
    signposts,
    island: {
      minDiag: floorEven(minDiag - 4),
      maxDiag: ceilEven(maxDiag + 4),
      minSpan: floorEven(minSpan - 6),
      maxSpan: ceilEven(maxSpan + 6),
    },
    bounds: {
      minGx: minGx - 3,
      maxGx: maxGx + 3,
      minGy: minGy - 3,
      maxGy: maxGy + 3,
    },
    monthsPerTile,
    totalSteps,
    refCash,
  };
}

export function findWalkPath(layout: IsoWorldLayout, startKey: string, targetKey: string): PathCell[] {
  if (startKey === targetKey) {
    const c = layout.cells.get(startKey);
    return c ? [c] : [];
  }
  const visited = new Set<string>([startKey]);
  const parent = new Map<string, string>();
  const q: string[] = [startKey];

  while (q.length > 0) {
    const cur = q.shift()!;
    if (cur === targetKey) break;
    const cell = layout.cells.get(cur);
    if (!cell) continue;
    for (const nb of cell.neighbors) {
      if (!visited.has(nb)) {
        visited.add(nb);
        parent.set(nb, cur);
        q.push(nb);
      }
    }
  }

  if (!visited.has(targetKey)) return [];
  const path: PathCell[] = [];
  let cur: string | undefined = targetKey;
  while (cur) {
    const c = layout.cells.get(cur);
    if (c) path.push(c);
    cur = parent.get(cur);
  }
  path.reverse();
  return path;
}
