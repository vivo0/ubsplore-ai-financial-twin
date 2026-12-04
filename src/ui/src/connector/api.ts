// Exact connector to the Python backend (api/main.py from game/walking-twin).
// Every financial number comes exclusively from the backend engine (engine/simulate.py).
import { backendLang, t } from "../i18n";

export const API_BASE: string =
  (import.meta.env?.VITE_API_URL as string | undefined) ?? "/api";

/** One sentence of the engine's plan language (contracts.models.Action). */
export interface Action {
  kind: "flow" | "job" | "change" | "transfer" | "loan" | "asset" | string;
  label?: string;
  start?: number;
  end?: number | null;
  offset?: number;
  amount?: number | null;
  currency?: string;
  direction?: "in" | "out";
  cadence?: "monthly" | "yearly" | "once";
  months?: number[];
  category?: string | null;
  target?: string | null;
  op?: "scale" | "set" | "stop" | null;
  factor?: number | null;
  gross_annual?: number | null;
  share?: number;
  refs?: Record<string, string>;
  sources?: Record<string, string>;
  [k: string]: unknown;
}

/** The engine's own description of an action (engine/language.py describe). */
export interface Described {
  text: string;
  source: "user" | "registry" | "estimate" | "observed" | string;
  source_label: string;
  kind?: string;
  name?: string;
  value?: string;
}

export interface Series {
  month: string[];
  net_worth: number[];
  cash: number[];
  debt: number[];
  income_net: number[];
  expenses: number[];
  critical: boolean[];
  assets: number[];
  loans: number[];
  overdraft: number[];
  shortfall: number[];
  savings: number[];
}

export interface GoalStatus {
  goal_id: string;
  name: string;
  target_chf: number;
  target_month: string;
  first_reached_month: string | null;
  reached_in_time: boolean;
}

/** A limit the person set in their own words; the backend chose the measure and the engine only checks it. */
export interface Limit {
  id: string;
  kind: string;
  threshold: number | null;
  label: string;
  [k: string]: unknown;
}

/** How a path fares against one limit in the central future. */
export interface LimitResult {
  id: string;
  label: string;
  met: boolean;
  first_breach_month: string | null;
  months_in_breach: number;
}

export interface LendingCheck {
  asset: string;
  month: string;
  own_funds_share: number;
  min_own_funds_share: number;
  own_funds_met: boolean;
  cost_share: number | null;
  max_cost_share: number;
  affordable: boolean;
  income_estimated: boolean;
}

interface AttributionRow { group: string; baseline: number; alternative: number; delta: number }
/** Why a path ends apart from the baseline: the gap split by ledger group (engine/attribution.py). */
export interface Attribution {
  net_worth: { total_delta: number; until_month: number; residual: number; by_group: AttributionRow[] };
}

export interface PlanResult {
  plan_id: string;
  plan_name: string;
  kpis: Record<string, number | null>;
  sustainable: boolean;
  unsustainable_from: string | null;
  goal_status: GoalStatus[];
  constraints?: LimitResult[];
  /** For each purchase financed with a mortgage: how a Swiss bank would judge it. Information only. */
  lending_checks?: LendingCheck[];
  checks: { n_checks: number; n_failed: number; failed: unknown[] };
  series: Series;
  opening: { cash: number; debt: number; assets: number; savings: number };
  events: { month: string; text: string }[];
}

export interface Compare {
  profile_id: string;
  start_month: string;
  horizon: number;
  plans: PlanResult[];
}

/** A goal declared along a branch. Amounts are the backend's hidden translation: never display them. */
export interface BranchGoal {
  goal_id: string;
  name: string;
  [hidden: string]: unknown;
}

export interface PlanIn {
  id: string;
  name: string;
  actions?: Action[];
  overrides?: Record<string, number>;
  goals?: BranchGoal[];
  constraints?: Limit[];
}

export interface Assumption {
  key: string;
  value: number;
  min: number | null;
  max: number | null;
  unit: string;
  source_type: "official" | "public_data" | "team_assumption";
  source: string;
  note: string;
}

export interface Example {
  id: string;
  name: string;
  description: string;
  actions: Action[];
  described: Described[];
}

export interface FlowLine {
  category: string;
  direction: "income" | "expense";
  kind: string;
  essential: boolean | null;
  monthly_chf: number;
}

export interface UnexpectedCalibration {
  n_events: number;
  months_observed: number;
  monthly_probability: number;
  mean_chf: number;
  min_chf: number;
  max_chf: number;
  observed_probability: number;
  observed_mean_chf: number;
  population_probability: number;
  population_mean_chf: number;
  personal_weight_frequency: number;
  personal_weight_size: number;
  population_profiles: number;
}

export interface Twin {
  as_of: string;
  identity: {
    synthetic: boolean;
    profile_id: string;
    display_name: string;
    age: number;
    city: string;
    canton: string;
    country: string;
    employment_status: string;
    household_type: string;
  };
  buckets: {
    cash: { value: number };
    investments: { value: number };
    pension: { value: number };
    debts: {
      liability_id: string;
      liability_type: string;
      principal_chf: number;
      annual_interest_rate: number | null;
      provenance: string;
    }[];
  };
  income: FlowLine[];
  expenses: FlowLine[];
  unexpected?: UnexpectedCalibration;
  goals: {
    goal_id: string;
    name: string;
    target_chf: number;
    target_date: string;
    priority: string;
  }[];
  opening_adjustments: {
    type: string;
    lender: string;
    principal_chf: number;
    annual_rate_key: string;
    note: string;
  }[];
  diagnostics: {
    months_observed: number;
    avg_monthly_income_chf: number;
    avg_monthly_expenses_chf: number;
    baseline_monthly_net_chf: number;
    sustainable: boolean;
    reconciled: boolean;
    reconciliation_max_abs_diff_chf: number;
  };
  notes: string[];
}

export interface PlanEndpointOut {
  plan: PlanResult;
  actions: Action[];
  warnings: string[];
  described: Described[];
}

export interface ProfileListItem {
  profile_id: string;
  display_name: string;
  age_at_start: number;
  city: string;
  canton: string;
  employment_status: string;
  household_type: string;
}

export interface ProfileInput {
  name: string;
  age: number;
  residence: string;
  details: string;
  goals: string;
  /** Language for any question the backend asks back. */
  lang?: string;
}

export interface PreparedProfile {
  profile: Omit<ProfileInput, "details" | "goals"> & {
    goals: { name: string }[];
    finances: { items: { kind: string; amount: number; period: string }[]; employment: string };
  };
  twin: Twin;
}

let personal: PreparedProfile | undefined;
export function registerPersonalProfile(profile: PreparedProfile) {
  personal = profile;
}

export function profilePayload(pid: string) {
  return pid === "personal" && personal
    ? { profile_id: pid, personal_profile: personal.profile }
    : { profile_id: pid };
}

export interface ProfilesResponse {
  total: number;
  items: ProfileListItem[];
}

export interface Health {
  status: string;
  profiles: number;
  worlds: number;
  ai?: boolean;
}

export interface AskOut {
  question: string;
  understood_as: string;
  not_supported: string | null;
  warnings: string[];
  assumptions: Record<string, number>;
  at_month: number;
  actions: Described[];
  kept_actions: Described[];
  ended: unknown;
  plan: { id: string; name: string; actions: Action[]; goals?: BranchGoal[]; constraints?: Limit[] } | null;
  /** Names of the limits this request added to the branch. */
  limits?: string[];
  /** Names of the goals this request added to the branch. */
  goals?: string[];
  /** City the person lives in after this change, when the request moves them; "" otherwise. */
  city?: string;
  comparison: Compare | null;
  facts: unknown[];
  /** Explanation object from the backend (mode: llm_grounded | deterministic_fallback | concept_glossary). */
  answer: { text: string; mode?: string } | null;
}

export interface Validation {
  reconciliation: Record<string, unknown>;
  backtest: Record<string, unknown>;
  engine_checks: string[];
  notes: string[];
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string
  ) {
    super(message);
  }
}

async function call<T>(path: string, body?: unknown): Promise<T> {
  let r: Response;
  try {
    r = await fetch(
      API_BASE + path,
      body === undefined
        ? undefined
        : {
            method: "POST",
            headers: { "content-type": "application/json" },
            body: JSON.stringify(body),
          }
    );
  } catch {
    throw new ApiError(0, t().api.unreachable);
  }
  const d = await r.json().catch(() => ({}));
  if (!r.ok) {
    const det = (d as { detail?: unknown }).detail;
    throw new ApiError(
      r.status,
      typeof det === "string" ? det : t().api.noAnswer(r.status)
    );
  }
  return d as T;
}

export interface WorldSummary {
  n_worlds: number;
  world_source: string;
  series: Record<"prices" | "wages" | "short_rate" | "loan_rate" | "unemployment" | "equity_return" |
    "fx_eur" | "fx_usd" | "fx_gbp", { p25: number[]; p75: number[] }>;
}

export const api = {
  /** The economy around a path: `assumptions` are the macro assumptions changed along it. */
  world: (horizon: number, assumptions: Record<string, number> = {}) =>
    call<WorldSummary>(`/world?horizon=${horizon}${Object.keys(assumptions).length
      ? `&assumptions=${encodeURIComponent(JSON.stringify(assumptions))}` : ""}`),
  /** Check actions against the profile before simulating: what does not apply comes back as a warning. */
  validate: (pid: string, actions: Action[], horizon = 120) =>
    call<{ actions: Action[]; warnings: string[] }>("/validate", { ...profilePayload(pid), actions, horizon }),
  health: () => call<Health>("/health"),
  profiles: (limit = 30, offset = 0, q?: string) =>
    call<ProfilesResponse>(
      `/profiles?limit=${limit}&offset=${offset}${q ? `&q=${encodeURIComponent(q)}` : ""}`
    ),
  prepareProfile: (input: ProfileInput) => call<PreparedProfile>("/profiles/custom", { ...input, lang: backendLang() }),
  twin: (pid: string) => pid === "personal" && personal ? Promise.resolve(personal.twin) : call<Twin>(`/twin/${encodeURIComponent(pid)}`),
  assumptions: () => call<Assumption[]>("/assumptions"),
  examples: () => call<Example[]>(`/examples?lang=${backendLang()}`),
  compare: (pid: string, plans: PlanIn[], horizon = 120) =>
    call<Compare>("/compare", { ...profilePayload(pid), plans, horizon }),
  runPlan: (
    pid: string,
    name: string,
    actions: Action[],
    horizon = 120,
    describe_from = 0
  ) =>
    call<PlanEndpointOut>("/plan", {
      ...profilePayload(pid),
      name,
      actions,
      horizon,
      describe_from,
      lang: backendLang(),
    }),
  ask: (
    pid: string,
    question: string,
    at_month: number,
    base_actions: Action[],
    base_goals: BranchGoal[],
    base_limits: Limit[],
    assumptions: Record<string, number>,
    horizon = 120
  ) =>
    call<AskOut>("/ai/ask", {
      assumptions,
      ...profilePayload(pid),
      question,
      at_month,
      base_actions,
      base_goals,
      base_limits,
      horizon,
      lang: backendLang(),
      explain: false,
    }),
  /** Translate a goal written in the person's own words into goals a branch can carry. */
  goals: (text: string) => call<{ goals: BranchGoal[] }>("/goals", { text, lang: backendLang() }),
  /** Translate a limit written in the person's own words into limits a branch can carry. */
  limits: (text: string) => call<{ limits: Limit[] }>("/limits", { text, lang: backendLang() }),
  /** Split the gap between a plan and the baseline, up to a month, by ledger group. */
  attribution: (pid: string, baseline: PlanIn, plan: PlanIn, until_month: number, horizon = 120) =>
    call<Attribution>("/attribution", { ...profilePayload(pid), baseline, plan, until_month, horizon }),
  validation: () => call<Validation>("/validation"),
};
