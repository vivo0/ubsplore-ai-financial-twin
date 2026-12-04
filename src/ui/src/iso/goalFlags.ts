// Where each goal's flag stands on a branch's road, and what it says.
// A flag is planted on the tile where the goal becomes more likely than not (50 of 100 simulated futures).
// A goal that never gets there keeps a faded flag at the end of the road, so it never vanishes from the map.

import type { PlanResult } from "../connector/api";
import type { BranchNode } from "../connector/engine";
import { monthIndex } from "../connector/twin";
import { goalSeries } from "../components/useStateRanges";

export interface GoalFlag {
  name: string;
  color: string;
  /** More likely than not from this tile on. False = the faded end-of-road flag. */
  reached: boolean;
  /** Share of futures that reached the goal by this tile; undefined while the futures are being simulated. */
  share: number | undefined;
}

const GOAL_COLORS = ["#0f766e", "#7c3aed", "#d97706", "#2563eb", "#be185d", "#4d7c0f"];
/** Colour of the goal at this position in the branch's goal list (profile goals first, then the branch's own). */
export function goalColor(index: number): string {
  return GOAL_COLORS[index % GOAL_COLORS.length];
}

const LIKELY = 0.5;
const placed = new WeakMap<PlanResult, Map<number, GoalFlag[]>>();

function place(node: BranchNode, parent: BranchNode | undefined, monthsPerTile: number): { flags: Map<number, GoalFlag[]>; final: boolean } {
  const flags = new Map<number, GoalFlag[]>();
  const months = node.res.series.month.length;
  const lastStep = Math.max(3, Math.ceil(months / monthsPerTile)) - 1;
  const forkStep = Math.min(lastStep, Math.floor(node.forkMonth / monthsPerTile));
  const inherited = new Set(parent?.res.goal_status.map((g) => g.name));
  const put = (step: number, flag: GoalFlag) => flags.set(step, [...(flags.get(step) ?? []), flag]);
  let final = true;
  node.res.goal_status.forEach((goal, index) => {
    const base = { name: goal.name, color: goalColor(index) };
    const series = goalSeries(node.res, goal.name);
    if (!series) {
      // Futures not simulated yet: show the central future's milestone for now.
      final = false;
      const month = monthIndex(goal.first_reached_month);
      if (month !== null) put(Math.max(forkStep, Math.floor(month / monthsPerTile)), { ...base, reached: true, share: undefined });
      return;
    }
    const month = series.findIndex((share) => share >= LIKELY);
    if (month < 0) {
      put(lastStep, { ...base, reached: false, share: series[series.length - 1] });
      return;
    }
    const step = Math.floor(month / monthsPerTile);
    // Before the fork the road belongs to the parent, which already carries the flag for a shared goal.
    if (step < forkStep && inherited.has(goal.name)) return;
    const at = Math.max(step, forkStep);
    put(at, { ...base, reached: true, share: series[Math.min(series.length - 1, (at + 1) * monthsPerTile - 1)] });
  });
  return { flags, final };
}

/** Goal flags standing on this branch's own tile at `step`. */
export function goalFlagsAt(node: BranchNode, nodes: Record<string, BranchNode>, step: number, monthsPerTile: number): GoalFlag[] {
  if (!node.res.goal_status.length) return [];
  let flags = placed.get(node.res);
  if (!flags) {
    const result = place(node, node.parentId ? nodes[node.parentId] : undefined, monthsPerTile);
    flags = result.flags;
    if (result.final) placed.set(node.res, flags);
  }
  return flags.get(step) ?? [];
}
