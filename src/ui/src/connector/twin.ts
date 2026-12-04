// Shared Twin state & registry metadata — mirrors game/src/twin.ts from game/walking-twin.
import type { Assumption, Example, Twin } from "./api";
import { monthShort } from "../i18n";

export const END_AGE = 90;
export const MAX_HORIZON = 840;

export interface GoalMeta {
  name: string;
  target: number;
  month: number | null;
  date: string;
}

export const T = {
  twin: null as Twin | null,
  pid: "P00001",
  name: "Alexia",
  city: "Lausanne",
  country: "CH",
  start: "2027-01",
  age0: 22,
  horizon: 120,
  registry: new Map<string, Assumption>(),
  examples: new Map<string, Example>(),
  goals: [] as GoalMeta[],
  ai: false,
  aiNote: "",
};

export function monthsBetween(a: string, b: string): number {
  const ay = +a.slice(0, 4),
    am = +a.slice(5, 7);
  const by = +b.slice(0, 4),
    bm = +b.slice(5, 7);
  return (by - ay) * 12 + (bm - am);
}

export function monthIndex(ym: string | null | undefined): number | null {
  return ym ? monthsBetween(T.start, ym.slice(0, 7)) : null;
}

/** "<short month> <year>" in the interface language; the year always comes last. */
export function monthName(m: number): string {
  const y = +T.start.slice(0, 4),
    m0 = +T.start.slice(5, 7) - 1 + Math.round(m);
  return `${monthShort(m0)} ${y + Math.floor(m0 / 12)}`;
}

export function age(m: number): string {
  const a = T.age0 + m / 12;
  return Number.isInteger(a) ? String(a) : a.toFixed(1);
}

/** Registry values with plan overrides applied, plus derived salary_entry_gross (mirrors engine/simulate.py). */
export function values(overrides: Record<string, number> = {}): Record<string, number> {
  const v: Record<string, number> = {};
  for (const [k, a] of T.registry) v[k] = a.value;
  Object.assign(v, overrides);
  v.salary_entry_gross = (v.salary_master_gross ?? 0) * (1 - (v.master_premium ?? 0));
  return v;
}

export function setTwin(
  twin: Twin,
  start: string,
  horizon: number,
  registry: Assumption[],
  examples: Example[],
  ai: boolean
): void {
  T.twin = twin;
  T.pid = twin.identity.profile_id;
  T.name = twin.identity.display_name;
  T.city = twin.identity.city;
  T.country = twin.identity.country || "CH";
  T.start = start;
  T.age0 = twin.identity.age + Math.max(0, monthsBetween(twin.as_of.slice(0, 7), start) - 1) / 12;
  T.age0 = Math.round(T.age0 * 12) / 12;
  T.horizon = horizon;
  T.registry = new Map(registry.map((a) => [a.key, a]));
  T.examples = new Map(examples.map((e) => [e.id, e]));
  T.goals = twin.goals.map((g) => ({
    name: g.name,
    target: g.target_chf,
    month: monthIndex(g.target_date),
    date: g.target_date,
  }));
  T.ai = ai;
  T.aiNote = ai ? "LLM composer active (/ai/ask)" : "Offline catalog mode (/examples + /compare)";
}

export const KEY_NAME: Record<string, string> = {
  inflation_annual: "Inflation",
  wage_growth_real_macro: "Real wage growth (economy)",
  short_rate_annual: "Short-term interest rate",
  equity_return_annual: "Stock-market return",
  loan_spread_annual: "Interest margin on debt",
  credit_cap_chf: "Credit limit at the bank",
  tax_rate_scale: "Tax level (1 = today)",
  salary_entry_growth_real: "Pay rise/yr (no master's)",
  salary_master_gross: "Salary after a master's",
  salary_master_growth_real: "Pay rise/yr (after master's)",
  tuition_semester: "Tuition per semester",
  study_material_semester: "Study material per semester",
  master_duration_months: "Length of master's",
  work_extra_costs_monthly: "Work-related costs",
  abroad_salary_gross_eur: "Salary in Berlin",
  abroad_growth_real: "Pay rise/yr (Berlin)",
  abroad_rent_eur: "Rent in Berlin",
  abroad_cost_factor: "Other costs in Berlin",
  abroad_deduction_rate: "Tax & deductions in Berlin",
  relocation_cost: "Moving costs & deposit",
  fx_eur_chf: "Euro exchange rate",
  master_premium: "Salary gap without master's",
  master_parttime_months: "Part-time master's length",
  parttime_share: "Part-time job share",
  frugal_factor: "Spending kept after cuts",
  invest_monthly: "Invested each month",
  cash_buffer_months: "Cash buffer (months of spending)",
};

export const keyName = (k: string): string => KEY_NAME[k] ?? k.replace(/_/g, " ");

const UNIT: Record<string, string> = {
  annuo: "per year",
  "quota del lordo": "share of gross",
  anni: "years",
  fattore: "factor",
  "mesi di spese": "months of spending",
  "si/no": "1 = yes, 0 = no",
  "CHF/anno": "CHF/yr",
  "CHF/semestre": "CHF/sem",
  mesi: "months",
  "CHF/mese": "CHF/mo",
  "EUR/anno": "EUR/yr",
  "EUR/mese": "EUR/mo",
  "CHF per EUR": "CHF/EUR",
  tasso: "rate",
  quota: "share",
};

export const unitEn = (u: string): string => UNIT[u] ?? u;

export function fmtValue(key: string, v: number): string {
  const u = T.registry.get(key)?.unit ?? "";
  if (
    ["annuo", "quota del lordo", "quota", "tasso", "probabilita al mese", "quota del salario coordinato"].includes(u)
  ) {
    return `${(v * 100).toLocaleString("en", { maximumFractionDigits: 2 })}%`;
  }
  return `${v.toLocaleString("de-CH", { maximumFractionDigits: 2 })} ${unitEn(u)}`.trim();
}
