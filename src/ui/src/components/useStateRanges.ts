import { useEffect, useState, useSyncExternalStore } from "react";
import { API_BASE, profilePayload, type PlanResult } from "../connector/api";
import type { BranchNode } from "../connector/engine";
import { statePlan } from "./statePlan";

type Band = Record<"p25" | "p75", number[]> & { active: boolean[] };
export type MonthlyBands = Record<string, Band>;
export function bounds(band: Band, month: number): [number, number] {
  return [band.p25[month], band.p75[month]];
}

interface RangeResult {
  bands: MonthlyBands;
  worlds: number;
  /** Goal name -> for each month, the share of simulated futures that have reached it by then. */
  goals: Record<string, number[]>;
  /** Share of simulated futures in which the plan runs out of money at some point. */
  unsustainable: number;
  /** Limit id -> share of simulated futures in which the path stays within it. */
  limits: Record<string, number>;
}

const odds = new WeakMap<PlanResult, Record<string, number[]>>();
/** Share of futures that reached the goal by this month; undefined until the futures are simulated. */
export function goalOdds(plan: PlanResult, name: string, month: number): number | undefined {
  const byMonth = odds.get(plan)?.[name];
  return byMonth && byMonth[Math.min(month, byMonth.length - 1)];
}
/** The whole month-by-month series for a goal; undefined until the futures are simulated. */
export function goalSeries(plan: PlanResult, name: string): number[] | undefined {
  return odds.get(plan)?.[name];
}

const loaded = new WeakMap<PlanResult, RangeResult>();
const listeners = new Set<() => void>();
let version = 0;
function subscribe(fn: () => void) {
  listeners.add(fn);
  return () => { listeners.delete(fn); };
}
/** A branch's simulated monthly ranges; undefined until its futures are simulated. Re-renders when they arrive. */
export function useBands(plan: PlanResult | undefined): MonthlyBands | undefined {
  useSyncExternalStore(subscribe, () => version);
  return plan && loaded.get(plan)?.bands;
}
/** Share of a branch's simulated futures that run out of money; undefined until they are simulated. */
export function useUnsustainableShare(plan: PlanResult | undefined): number | undefined {
  useSyncExternalStore(subscribe, () => version);
  return plan && loaded.get(plan)?.unsustainable;
}
/** For each of a branch's limits, the share of simulated futures that stay within it. */
export function useLimitShares(plan: PlanResult | undefined): Record<string, number> | undefined {
  useSyncExternalStore(subscribe, () => version);
  return plan && loaded.get(plan)?.limits;
}
/** "CHF low to high" across the middle half of the simulated futures. */
export function rangeText(band: Band, month: number, format: (value: number) => string, join: (low: string, high: string) => string): string {
  const [low, high] = bounds(band, Math.min(month, band.p25.length - 1));
  const text = (value: number) => format(value).replace(/^-/, "\u2212");
  return `CHF ${text(low) === text(high) ? text(low) : join(text(low), text(high))}`;
}

const requests = new WeakMap<PlanResult, Promise<RangeResult>>();

function loadRange(profile: string, node: BranchNode): Promise<RangeResult> {
  const cached = requests.get(node.res);
  if (cached) return cached;
  const request = fetch(API_BASE + "/futures", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      ...profilePayload(profile),
      plans: [statePlan(node)],
      horizon: node.res.series.month.length,
      n: 200, monthly_ranges: true,
    }),
  }).then(async (response) => {
    if (!response.ok) throw new Error("Simulated range unavailable");
    const data = await response.json();
    const bands: MonthlyBands = data.plans[node.id].monthly_ranges;
    if (!bands?.net_worth) throw new Error("Monthly ranges unavailable");
    const goals: Record<string, number[]> = data.plans[node.id].prob_goal_by_month ?? {};
    odds.set(node.res, goals);
    const result = { bands, worlds: data.n_worlds as number, goals, unsustainable: data.plans[node.id].prob_unsustainable as number,
      limits: Object.fromEntries(((data.plans[node.id].constraints ?? []) as { id: string; prob_met: number }[]).map((c) => [c.id, c.prob_met])) };
    loaded.set(node.res, result);
    version++;
    listeners.forEach((fn) => fn());
    return result;
  }).catch((error) => {
    requests.delete(node.res);
    throw error;
  });
  requests.set(node.res, request);
  return request;
}

/** Simulate a branch's futures in the background so the map can place its goal flags. */
export function loadGoalOdds(profile: string, node: BranchNode): Promise<void> {
  return loadRange(profile, node).then(() => undefined, () => undefined);
}

export function useStateRanges(profile: string, node: BranchNode, enabled: boolean) {
  const [result, setResult] = useState<{ plan: PlanResult; range: RangeResult | null }>();
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!enabled) return;
    let active = true;
    const submit = (range: RangeResult | null) => {
      if (active) setResult({ plan: node.res, range });
    };
    // Briefly debounce navigation so skipped scenarios do not start expensive simulations.
    const timer = window.setTimeout(() => loadRange(profile, node).then(submit, () => submit(null)), 200);
    return () => { active = false; window.clearTimeout(timer); };
  }, [node, profile, attempt, enabled]);

  const range = result?.plan === node.res ? result.range : undefined;
  function retry() {
    setResult(undefined);
    setAttempt(value => value + 1);
  }
  return { range, retry };
}
