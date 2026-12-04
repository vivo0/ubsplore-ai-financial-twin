// Turns a request into a branch. Free text is read only by the AI composer (POST /ai/ask): nothing here
// guesses a plan from keywords. Without the AI, only the idea chips work, from the backend's catalogue
// (/examples), checked against the profile (/validate) and simulated by the engine (/compare).

import { api, ApiError, type Action, type BranchGoal, type Described, type Limit, type PlanResult } from "./api";
import {
  endJobsAt,
  fetchPlanResults,
  shiftTo,
  type BranchNode,
  type Country,
} from "./engine";
import { monthName, T, values } from "./twin";
import { numberFormat, t } from "../i18n";

export type Template =
  | "work_now"
  | "master"
  | "master_parttime"
  | "abroad"
  | "frugal"
  | "invest_monthly"
  | "gap"
  | "nowork";

export interface DecisionOutcome {
  kind: "plan";
  label: string;
  city: string;
  country: Country;
  actions: Action[];
  overrides: Record<string, number>;
  goals: BranchGoal[];
  limits: Limit[];
  added: Described[];
  origin: "ai" | "template";
  read: string;
  notes: string[];
  res: PlanResult;
}

export interface DecisionRefusal {
  kind: "refuse";
  title: string;
  lines: string[];
}

export type ResolveResult = DecisionOutcome | DecisionRefusal;

const label = (tmpl: Template): string => t().decide.labels[tmpl];

function shiftDates(text: string, by: number): string {
  if (!by) return text;
  const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  return text.replace(
    /\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) (\d{4})\b/g,
    (_, m: string, y: string) => {
      const i = MON.indexOf(m);
      const idx = (+y - +T.start.slice(0, 4)) * 12 + i - (+T.start.slice(5, 7) - 1);
      return monthName(idx + by);
    }
  );
}

export async function resolveDecision(
  prompt: string,
  parent: BranchNode,
  forkMonth: number,
  explicitTemplate?: Template
): Promise<ResolveResult> {
  const text = prompt.trim();
  const baseActions = parent.actions;
  const baseOverrides = { ...parent.overrides };
  const baseGoals = parent.goals;
  const baseLimits = parent.limits;

  // 2. If backend AI composer is enabled (OPEN_ROUTER_KEY present), call POST /ai/ask. The idea chips come here
  //    too: their text is a request like any other, so the composer fits it to this person and this path.
  if (T.ai) {
    try {
      const d = await api.ask(T.pid, text, forkMonth, baseActions, baseGoals, baseLimits, baseOverrides, T.horizon);
      // Where the person lives comes from the composer, and the country from the job it composed.
      const city = d.city || parent.city;
      const job = (d.plan?.actions ?? []).filter((a) => a.kind === "job").pop();
      const country: Country = !d.city ? parent.country
        : job?.currency === "EUR" ? "DE" : job?.currency === "GBP" ? "UK" : job ? "CH" : parent.country;
      // The backend has already simulated the new plan under the branch's assumptions plus the new ones.
      const simulated = d.comparison?.plans[d.comparison.plans.length - 1];
      const notes = [
        ...(d.not_supported ? [`Not included: ${d.not_supported}`] : []),
        ...d.warnings,
      ];
      if (d.plan && (d.actions?.length || d.goals?.length || d.limits?.length || (Array.isArray(d.ended) && d.ended.length))) {
        const overrides = { ...baseOverrides, ...(d.assumptions ?? {}) };
        const goals = d.plan.goals ?? baseGoals;
        const limits = d.plan.constraints ?? baseLimits;
        const res = simulated ?? (
          await fetchPlanResults([{ key: "new", actions: d.plan.actions, overrides, goals, limits }])
        ).get("new")!;
        return {
          kind: "plan",
          label: d.plan.name.replace(/\s+from month \d+$/i, ""),
          city,
          country,
          actions: d.plan.actions,
          overrides,
          goals,
          limits,
          added: [
            ...(d.goals ?? []).map((name) => ({ text: t().goals.added(name), source: "user", source_label: "you said" })),
            ...(d.limits ?? []).map((name) => ({ text: t().limits.added(name), source: "user", source_label: "you said" })),
            ...d.actions,
          ],
          origin: "ai",
          read: d.understood_as,
          notes,
          res,
        };
      }
      if (Object.keys(d.assumptions ?? {}).length) {
        const overrides = { ...baseOverrides, ...d.assumptions };
        const res = simulated ?? (await fetchPlanResults([{ key: "new", actions: baseActions, overrides, goals: baseGoals, limits: baseLimits }])).get(
          "new"
        )!;
        return {
          kind: "plan",
          label: d.understood_as.slice(0, 26) || t().decide.assumptionChange,
          city,
          country,
          actions: baseActions,
          overrides,
          goals: baseGoals,
          limits: baseLimits,
          added: Object.entries(d.assumptions).map(([k, v]) => ({
            text: `${k} = ${v}`,
            source: "user",
            source_label: "AI assumption",
          })),
          origin: "ai",
          read: d.understood_as,
          notes,
          res,
        };
      }
      // A pure concept question ("What is inflation?") is answered by the backend glossary, not simulated.
      if (d.answer?.mode === "concept_glossary") {
        return { kind: "refuse", title: t().decide.plainWords, lines: [d.answer.text] };
      }
      return {
        kind: "refuse",
        title: t().decide.tryChange,
        lines: [
          ...(d.not_supported ? [d.not_supported] : []),
          ...d.warnings.filter((warning) => warning !== d.not_supported),
          t().decide.example,
        ],
      };
    } catch (e) {
      if (e instanceof ApiError && e.status === 503) {
        T.ai = false;
        T.aiNote = "AI key not configured; using backend catalog";
      } else if (e instanceof ApiError) {
        return {
          kind: "refuse",
          title: t().decide.aiError(e.status),
          lines: [e.message],
        };
      } else {
        throw e;
      }
    }
  }

  // 3. Without the AI only an idea chip can be simulated, from the backend's catalogue.
  const tmpl = explicitTemplate;
  if (!tmpl) {
    return {
      kind: "refuse",
      title: t().decide.notRecognized,
      lines: [t().decide.catalogHint],
    };
  }
  const city = tmpl === "abroad" ? "Berlin" : parent.city;
  const country: Country = tmpl === "abroad" ? "DE" : parent.country;

  const v = values(baseOverrides);
  const ex = T.examples.get(tmpl);
  let actions: Action[];
  let added: Described[];
  const notes: string[] = [];
  if (!T.ai) {
    notes.push("Engine catalog plan executed via POST /compare (set OPEN_ROUTER_KEY in .env for free-form LLM composer).");
  }

  if (ex) {
    // The catalogue is written for one kind of profile: keep only what applies to this one.
    const checked = await api.validate(T.pid, shiftTo(ex.actions, forkMonth), T.horizon);
    if (!checked.actions.length) {
      return { kind: "refuse", title: t().decide.noEffect, lines: checked.warnings };
    }
    notes.push(...checked.warnings);
    const newActions = checked.actions;
    const hasJob = ex.actions.some((a) => a.kind === "job");
    const hadJob = baseActions.some((a) => a.kind === "job");
    actions = [...(hasJob ? endJobsAt(baseActions, forkMonth) : baseActions), ...newActions];
    added = ex.described.map((d) => ({
      ...d,
      text: shiftDates(d.text, forkMonth),
    }));
    if (hasJob && hadJob) {
      added.unshift({
        text: `${monthName(forkMonth)}: earlier job ends when the new plan begins`,
        source: "user",
        source_label: "engine rule",
      });
    }
  } else {
    const n = tmpl === "gap" ? 12 : 6;
    const cats = (T.twin?.income ?? []).map((l) => l.category);
    const stopActs: Action[] = [
      {
        kind: "change",
        op: "stop",
        target: "jobs",
        start: 0,
        end: n,
        offset: forkMonth,
        label: t().decide.noPay(label(tmpl)),
      },
      ...cats.map(
        (c): Action => ({
          kind: "change",
          op: "stop",
          target: c,
          start: 0,
          end: n,
          offset: forkMonth,
        })
      ),
    ];
    actions = [...baseActions, ...stopActs];
    added = [
      {
        text: `From ${monthName(forkMonth)} to ${monthName(forkMonth + n)}: no pay from jobs or current income; expenses continue.`,
        source: "user",
        source_label: "catalog",
      },
    ];
  }

  const res = (await fetchPlanResults([{ key: "new", actions, overrides: baseOverrides, goals: baseGoals, limits: baseLimits }])).get("new")!;
  const planLabel =
    tmpl === "frugal"
      ? t().decide.cutExtras(Math.round((v.frugal_factor ?? 0.8) * 100))
      : tmpl === "invest_monthly"
        ? t().decide.investMonthly(numberFormat({ maximumFractionDigits: 0 }).format(Math.round(v.invest_monthly ?? 300)))
        : label(tmpl);

  return {
    kind: "plan",
    label: planLabel,
    city,
    country,
    actions,
    overrides: baseOverrides,
    goals: baseGoals,
    limits: baseLimits,
    added,
    origin: "template",
    read: `Catalog plan: ${planLabel}`,
    notes,
    res,
  };
}
