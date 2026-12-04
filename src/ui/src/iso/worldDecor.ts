/**
 * Balanced procedural flora, cozy cottages & Swiss animal decorator.
 *
 * - Houses: only middle-tier cozy cottages with red/gray roofs (prop_chalet, prop_house_blue,
 *   prop_cottage_modest) with anti-clumping spacing.
 * - Flora: black pines (prop_pine_0/1), bushes (prop_bush) and tall grass (prop_tall_grass).
 * - Animals: Swiss spotted cows, white/black sheep (in cozy pairs), red foxes near pines/bushes,
 *   and tuxedo village cats beside chalets.
 */

import type { BranchNode } from "../connector/engine";
import { cellKey, type IsoWorldLayout } from "./layoutTree";

export interface WorldDecor {
  props: Map<string, string>;
  groundOverrides: Map<string, string>;
}

const HOUSE_TYPES = new Set(["prop_chalet", "prop_house_blue", "prop_cottage_modest"]);
const FLORA_COVER = new Set(["prop_pine_0", "prop_pine_1", "prop_bush"]);

function hashCoord(gx: number, gy: number, salt = 0): number {
  let n = Math.imul(gx, 374761393) + Math.imul(gy, 668265263) + Math.imul(salt, 1442695041);
  n = Math.imul(n ^ (n >>> 13), 1274126177);
  return ((n ^ (n >>> 16)) >>> 0) % 1000;
}

export function buildWorldDecor(
  _nodes: Record<string, BranchNode>,
  _rootId: string,
  layout: IsoWorldLayout
): WorldDecor {
  const props = new Map<string, string>();
  const groundOverrides = new Map<string, string>();

  const isFree = (gx: number, gy: number): boolean => {
    const k = cellKey(gx, gy);
    return !layout.cells.has(k) && !layout.bleeds.has(k) && !props.has(k) && !groundOverrides.has(k);
  };

  const isNearRoad = (gx: number, gy: number): boolean => {
    for (let dx = -1; dx <= 1; dx++) {
      for (let dy = -1; dy <= 1; dy++) {
        if ((dx !== 0 || dy !== 0) && layout.cells.has(cellKey(gx + dx, gy + dy))) return true;
      }
    }
    return false;
  };

  const hasAdjacentProp = (gx: number, gy: number, set: Set<string>): boolean => {
    for (let dx = -1; dx <= 1; dx++) {
      for (let dy = -1; dy <= 1; dy++) {
        if (dx === 0 && dy === 0) continue;
        const p = props.get(cellKey(gx + dx, gy + dy));
        if (p && set.has(p)) return true;
      }
    }
    return false;
  };

  const decorateTile = (gx: number, gy: number) => {
    if (!isFree(gx, gy)) return;

    const r = hashCoord(gx, gy, 17);
    const r2 = hashCoord(gx, gy, 73);
    const nearRoad = isNearRoad(gx, gy);

    const houseCut = nearRoad ? 70 : 48;
    const pineCut = houseCut + (nearRoad ? 55 : 95);
    const bushCut = pineCut + (nearRoad ? 70 : 65);
    const grassCut = bushCut + (nearRoad ? 95 : 90);

    if (r < houseCut && !hasAdjacentProp(gx, gy, HOUSE_TYPES)) {
      const house = r2 < 450 ? "prop_chalet" : r2 < 820 ? "prop_house_blue" : "prop_cottage_modest";
      props.set(cellKey(gx, gy), house);
    } else if (r < pineCut) {
      props.set(cellKey(gx, gy), r2 < 520 ? "prop_pine_0" : "prop_pine_1");
    } else if (r < bushCut) {
      props.set(cellKey(gx, gy), "prop_bush");
    } else if (r < grassCut) {
      props.set(cellKey(gx, gy), "prop_tall_grass");
    } else if (nearRoad && r > 982) {
      props.set(cellKey(gx, gy), "prop_lamp");
    }
  };

  const coords: Array<[number, number]> = [];
  if (layout.viewMode === "vertical") {
    const { minDiag, maxDiag, minSpan, maxSpan } = layout.island;
    for (let diag = minDiag + 1; diag <= maxDiag - 1; diag++) {
      for (let span = minSpan + 1; span <= maxSpan - 1; span++) {
        if ((diag + span) % 2 !== 0) continue;
        coords.push([(diag + span) >> 1, (diag - span) >> 1]);
      }
    }
  } else {
    const { minGx, maxGx, minGy, maxGy } = layout.bounds;
    for (let gy = minGy; gy <= maxGy; gy++) {
      for (let gx = minGx; gx <= maxGx; gx++) {
        coords.push([gx, gy]);
      }
    }
  }

  for (const [gx, gy] of coords) decorateTile(gx, gy);

  // Second pass: populate open meadow spaces with Swiss cows, sheep & red foxes
  // (sleeping cats are drawn directly curled up against cottage front walls in IsometricCanvas)
  const COW_OR_SHEEP = new Set(["prop_cow_0", "prop_cow_1", "prop_sheep_0", "prop_sheep_1"]);
  for (const [gx, gy] of coords) {
    if (!isFree(gx, gy)) continue;
    const ra = hashCoord(gx, gy, 199);
    const rb = hashCoord(gx, gy, 311);
    const nearRoad = isNearRoad(gx, gy);
    const nearHouse = hasAdjacentProp(gx, gy, HOUSE_TYPES);
    const nearFlora = hasAdjacentProp(gx, gy, FLORA_COVER);

    if (
      nearFlora &&
      !nearRoad &&
      ra < 16 &&
      !hasAdjacentProp(gx, gy, new Set(["prop_fox_0"])) &&
      !hasAdjacentProp(gx - 1, gy - 1, new Set(["prop_fox_0"])) &&
      !hasAdjacentProp(gx + 1, gy + 1, new Set(["prop_fox_0"]))
    ) {
      props.set(cellKey(gx, gy), "prop_fox_0");
      continue;
    }

    if (!nearRoad && !nearHouse) {
      if (ra < 42 && !hasAdjacentProp(gx, gy, COW_OR_SHEEP)) {
        props.set(cellKey(gx, gy), rb % 2 === 0 ? "prop_cow_0" : "prop_cow_1");
      } else if (ra >= 42 && ra < 96) {
        const companionSheep = hasAdjacentProp(gx, gy, new Set(["prop_sheep_0", "prop_sheep_1"]));
        if (!companionSheep || rb < 350) {
          props.set(cellKey(gx, gy), rb % 2 === 0 ? "prop_sheep_0" : "prop_sheep_1");
        }
      }
    }
  }

  return { props, groundOverrides };
}
