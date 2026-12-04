// Engine tree & plan helpers — mirrors game/src/engine.ts + game/src/tree.ts from game/walking-twin.
// Zero math is computed here: every monthly series is fetched from POST /compare (engine/simulate.py).

import { api, type Action, type BranchGoal, type Described, type Limit, type PlanIn, type PlanResult } from "./api";
import { monthIndex, T, values } from "./twin";

export type Country = "CH" | "DE" | "UK";
export type Origin = "catalog" | "ai" | "template" | "whatif" | "continue";

export interface BranchNode {
  id: string;
  parentId: string | null;
  forkMonth: number;
  label: string;
  city: string;
  country: Country;
  colorHex: string;
  actions: Action[];
  overrides: Record<string, number>;
  /** Goals declared from the map along this branch (inherited by its children). */
  goals: BranchGoal[];
  /** Limits the person set in their own words (inherited by child branches). */
  limits: Limit[];
  added: Described[];
  origin: Origin;
  promptText: string;
  read: string;
  notes: string[];
  res: PlanResult;
}

export const BRANCH_COLORS = [
  "#d2a36a", // baseline
  "#3b82f6", // cobalt
  "#10b981", // emerald
  "#f59e0b", // amber
  "#ec4899", // rose
  "#8b5cf6", // violet
  "#06b6d4", // cyan
  "#f97316", // orange
];

export function openingNetWorth(r: PlanResult): number {
  const o = r.opening;
  return Math.round((o.cash + o.savings + o.assets - o.debt) * 100) / 100;
}

export interface PathStats {
  openingNw: number;
  closingNw: number;
  closingCash: number;
  closingDebt: number;
  minCash: number;
  minCashMonth: number;
  minNw: number;
  minNwMonth: number;
  monthsInRed: number;
  firstShortfallMonth: number | null;
  unsustainableMonth: number | null;
}

export function statsOf(r: PlanResult): PathStats {
  const openNw = openingNetWorth(r);
  const nw = r.series.net_worth;
  const cash = r.series.cash;
  const debt = r.series.debt;
  const sf = r.series.shortfall;

  let minCash = r.opening.cash;
  let minCashM = 0;
  let minNw = openNw;
  let minNwM = 0;
  let red = 0;
  let firstSf: number | null = null;

  for (let m = 0; m < nw.length; m++) {
    if (cash[m] < minCash) {
      minCash = cash[m];
      minCashM = m;
    }
    if (nw[m] < minNw) {
      minNw = nw[m];
      minNwM = m;
    }
    if (cash[m] < 0 || nw[m] < 0 || r.series.critical[m]) red++;
    if (firstSf === null && (sf[m] > 0.5 || cash[m] < 0)) {
      firstSf = m;
    }
  }

  return {
    openingNw: openNw,
    closingNw: nw.length ? nw[nw.length - 1] : openNw,
    closingCash: cash.length ? cash[cash.length - 1] : r.opening.cash,
    closingDebt: debt.length ? debt[debt.length - 1] : r.opening.debt,
    minCash,
    minCashMonth: minCashM,
    minNw,
    minNwMonth: minNwM,
    monthsInRed: red,
    firstShortfallMonth: firstSf,
    unsustainableMonth: monthIndex(r.unsustainable_from),
  };
}

export function actionSpan(a: Action, v: Record<string, number>, horizon: number): [number, number] {
  const ref = (f: string) => {
    const r = a.refs?.[f];
    return r ? v[r.slice(1)] : undefined;
  };
  const off = a.offset ?? 0;
  const s = off + (ref("start") ?? a.start ?? 0);
  const e = ref("end") ?? a.end;
  return [Math.round(s), e === null || e === undefined ? horizon : Math.round(off + e)];
}

export function refsOf(actions: Action[]): string[] {
  const out: string[] = [];
  for (const a of actions) {
    for (const r of Object.values(a.refs ?? {})) {
      const k = r.slice(1);
      if (!out.includes(k)) out.push(k);
    }
  }
  return out;
}

/** End existing jobs & work costs at month m so a new job replaces instead of stacking. */
export function endJobsAt(actions: Action[], m: number): Action[] {
  return actions.map((a) => {
    if (a.kind !== "job" && a.category !== "work_costs") return a;
    const v = values();
    const [s, e] = actionSpan(a, v, 1e9);
    if (e <= m) return a;
    if (s >= m) {
      return {
        ...a,
        end: a.start ?? 0,
        refs: Object.fromEntries(Object.entries(a.refs ?? {}).filter(([k]) => k !== "end")),
      };
    }
    return {
      ...a,
      end: m - (a.offset ?? 0),
      refs: Object.fromEntries(Object.entries(a.refs ?? {}).filter(([k]) => k !== "end")),
    };
  });
}

export function shiftTo(actions: Action[], m: number): Action[] {
  return actions.map((a) => ({ ...a, offset: (a.offset ?? 0) + m }));
}

/** Fetch engine results from POST /compare, de-duplicated by (actions, overrides). */
export async function fetchPlanResults(
  plans: { key: string; actions: Action[]; overrides: Record<string, number>; goals?: BranchGoal[]; limits?: Limit[] }[]
): Promise<Map<string, PlanResult>> {
  const uniq = new Map<string, PlanIn>();
  const keyOf = new Map<string, string>();
  const sig = (a: Action[], o: Record<string, number>, g: BranchGoal[] = [], l: Limit[] = []) => JSON.stringify([a, o, g, l]);

  for (const p of plans) {
    const s = sig(p.actions, p.overrides, p.goals, p.limits);
    if (!uniq.has(s)) {
      uniq.set(s, {
        id: `p${uniq.size}`,
        name: p.key,
        actions: p.actions,
        overrides: p.overrides,
        goals: p.goals ?? [],
        constraints: p.limits ?? [],
      });
    }
    keyOf.set(p.key, s);
  }

  const out = new Map<string, PlanResult>();
  if (!uniq.size) return out;
  const res = await api.compare(T.pid, [...uniq.values()], T.horizon);
  const byId = new Map(res.plans.map((p) => [p.plan_id, p]));
  for (const [key, s] of keyOf) {
    const found = byId.get(uniq.get(s)!.id);
    if (found) out.set(key, found);
  }
  return out;
}
