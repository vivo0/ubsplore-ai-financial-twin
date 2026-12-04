"""AI Financial Twin REST API. Run: .venv/bin/uvicorn api.main:app --reload

Based on the original AI Financial Twin concept and innovation framework conceived and developed by Stefania Stan.
Supports synthetic challenge profiles and user-declared starting figures. Only the deterministic engine calculates numbers.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
import uuid

from pydantic import BaseModel, Field

from ai import composer, explainer, limits as limits_ai, profile as profile_parser
from ai.llm import LANG_PATTERN, LLMError, available as ai_available, written_lang
from contracts.models import Action, Assumption, Constraint, Decision, Goal, Plan, PlannedDecision, Trajectory, TwinState
from engine import analysis, constraints as limits_engine
from engine.attribution import attribution_summary
from engine.language import describe
from engine.registry import assumptions_registry, decision_catalog, default_assumptions, examples
from engine.simulate import Dice, simulate
from engine.worlds import breakeven_master_premium, load_world, n_worlds, run_many, world_source
from twin.build_state import build_state
from twin.personal import PERSONAL_ID, PersonalProfile, ProfileError, SetupInput
from twin.reconcile import reconcile_all, summary as reconcile_summary
from twin.sources import profiles

PROVENANCE = "Synthetic data used for UBS challenge"
ATTRIBUTION = "Based on the original AI Financial Twin concept and innovation framework conceived and developed by Stefania Stan."
DISCLAIMER = "Exploratory conditional simulations using synthetic data used for UBS challenge — not forecasts or personalized financial advice."
LIMITATIONS = [
    "All profiles and transaction histories are synthetic data used for UBS challenge — not real UBS client records or representative Swiss statistics.",
    "Cantonal tax rates use indicative CH-VD brackets; other cantons fall back to CH-VD with a warning.",
    "Existing synthetic-liabilities.csv debts have monthly_payment_chf=0 in source CSVs and are amortized over an explicit, user-editable default term (existing_debt_term_months).",
    "Macroeconomic paths (inflation, returns, FX, stress worlds) are conditional assumptions, not guaranteed forecasts.",
]

def _profile_notice(state: TwinState) -> dict:
    if state.identity.synthetic:
        return {"provenance": PROVENANCE, "disclaimer": DISCLAIMER, "limitations": LIMITATIONS}
    return {
        "provenance": "User-reported starting figures",
        "disclaimer": "Exploratory simulation using your starting figures and the model's assumptions.",
        "limitations": ["Unspecified amounts start at zero.", LIMITATIONS[1],
                        "Declared debt uses the model's default repayment term.", LIMITATIONS[3]],
    }


app = FastAPI(
    title="UBSPLORE — AI Financial Twin",
    version="0.2",
    description=f"{PROVENANCE}. {DISCLAIMER} {ATTRIBUTION}",
)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


class ApiPrefix:
    """The React interface calls the API under /api (as its dev proxy does): the same routes answer there."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"].startswith("/api/"):
            scope = {**scope, "path": scope["path"][4:], "raw_path": scope.get("raw_path", b"")[4:]}
        await self.inner(scope, receive, send)


app.add_middleware(ApiPrefix)


@lru_cache(maxsize=256)
def _state(profile_id: str) -> TwinState:
    try:
        return build_state(profile_id)
    except KeyError:
        raise HTTPException(404, f"Unknown profile: {profile_id}")


def _check_assumptions(a: Optional[dict[str, float]]) -> dict[str, float]:
    reg = assumptions_registry()
    unknown = sorted(set(a or {}) - set(reg))
    if unknown:
        raise HTTPException(422, f"Unknown assumptions: {unknown}")
    return a or {}


def _default_plans() -> list[Plan]:
    return [Plan(id="baseline", name="Carry on as today")] + [
        Plan(id=d.id, name=d.name, decisions=[PlannedDecision(decision_id=d.id)])
        for d in decision_catalog().values() if d.id not in ("frugal", "invest_monthly")
    ]


class ProfileRequest(BaseModel):
    profile_id: str = "P00001"
    personal_profile: PersonalProfile | None = None

    def state(self) -> TwinState:
        if self.profile_id == PERSONAL_ID and self.personal_profile is not None:
            try:
                return self.personal_profile.twin()
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
        if self.profile_id == PERSONAL_ID or self.personal_profile is not None:
            raise HTTPException(422, "Personal profile and profile ID must match")
        return _state(self.profile_id)


class SimulateRequest(ProfileRequest):
    plan: Plan = Field(default_factory=lambda: Plan(id="baseline", name="Carry on as today"))
    assumptions: dict[str, float] = Field(default_factory=dict)
    horizon: int = Field(120, ge=1, le=120)
    world: Optional[int] = Field(None, description="Simulated world index; empty = central world")
    personal_events: bool = Field(False, description="Stochastic personal events (requires world)")
    seed: int = 0


class CompareRequest(ProfileRequest):
    plans: list[Plan] = Field(default_factory=list)
    assumptions: dict[str, float] = Field(default_factory=dict)
    horizon: int = Field(120, ge=1, le=120)


class FuturesRequest(CompareRequest):
    monthly_ranges: bool = False
    n: int = Field(300, ge=10, le=1000)
    personal_events: bool = True
    seed: int = 0


@app.get("/health")
def health():
    return {
        "status": "ok",
        "profiles": int(len(profiles())),
        "worlds": n_worlds(),
        "world_source": world_source(),
        "ai_configured": ai_available(),
        "ai": ai_available(),
        "provenance": PROVENANCE,
        "attribution": ATTRIBUTION,
    }


@app.get("/profiles")
def list_profiles(limit: int = 50, offset: int = 0, q: Optional[str] = None):
    df = profiles()
    if q:
        m = df.apply(lambda r: q.lower() in " ".join(map(str, r.values)).lower(), axis=1)
        df = df[m]
    cols = ["profile_id", "display_name", "age_at_start", "city", "canton", "employment_status", "household_type"]
    return {"total": int(len(df)), "items": df[cols].iloc[offset:offset + limit].to_dict("records")}


_SETUP_MESSAGES = {
    "no_ai": {
        "it": "L'IA non è configurata. Riprova più tardi o lascia vuoti i campi di testo.",
        "en": "The AI is not configured. Try again later or leave the text fields empty.",
        "de": "Die KI ist nicht konfiguriert. Versuche es später oder lass die Textfelder leer.",
        "fr": "L'IA n'est pas configurée. Réessaie plus tard ou laisse les champs de texte vides.",
    },
    "ai_failed": {
        "it": "L'IA non ha potuto leggere i dati. Riprova tra poco.",
        "en": "The AI could not read the data. Try again in a moment.",
        "de": "Die KI konnte die Angaben nicht lesen. Versuche es gleich noch einmal.",
        "fr": "L'IA n'a pas pu lire les données. Réessaie dans un instant.",
    },
}


@app.post("/profiles/custom")
def prepare_profile(req: SetupInput):
    if (req.details or req.goals) and not ai_available():
        raise HTTPException(503, _SETUP_MESSAGES["no_ai"][req.lang])
    try:
        finances = profile_parser.parse_finances(req.details, lang=req.lang)
        goals = profile_parser.parse_goals(req.goals, lang=req.lang)
        profile = PersonalProfile(**req.model_dump(exclude={"details", "goals", "lang"}), finances=finances, goals=goals)
        return {"profile": profile, "twin": profile.twin()}
    except (LLMError, UnicodeError) as exc:
        raise HTTPException(502, _SETUP_MESSAGES["ai_failed"][req.lang]) from exc
    except ProfileError as exc:
        raise HTTPException(422, exc.message(req.lang)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


class GoalText(BaseModel):
    text: str = Field(min_length=3, max_length=500)
    lang: str = Field("en", pattern=LANG_PATTERN)


@app.post("/goals")
def translate_goals(req: GoalText):
    """A goal in the person's words -> goals a plan can carry. Their amounts are an internal translation."""
    if not ai_available():
        raise HTTPException(503, "AI not configured: OPEN_ROUTER_KEY is missing")
    try:
        found = profile_parser.parse_goals(req.text.strip(), lang=req.lang)
    except (LLMError, UnicodeError) as exc:
        raise HTTPException(502, "The goal could not be read. Try again in a moment.") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    stamp = uuid.uuid4().hex[:8]
    return {"goals": [g.goal(f"added_{stamp}_{i}") for i, g in enumerate(found)]}


@app.get("/twin/{profile_id}", response_model=TwinState)
def twin(profile_id: str):
    return _state(profile_id)


@app.get("/assumptions", response_model=list[Assumption])
def assumptions():
    return list(assumptions_registry().values())


_WORLD_KEYS = ("loan_spread_annual", "legal_max_credit_rate")


@lru_cache(maxsize=16)
def _world_summary(horizon: int, changed: tuple = ()) -> dict:
    """Monthly macro parameters across the same economic worlds used by the simulation."""
    import numpy as np
    from engine.world import central_world, shifted_world
    ref = default_assumptions()
    a = {**ref, **dict(changed)}
    c = central_world(horizon, a)
    worlds = [shifted_world(load_world(i, horizon), a, ref) for i in range(n_worlds())]

    def band(samples, central=None):
        q = np.percentile(samples, [5, 25, 50, 75, 95], axis=0).round(5)
        return {"central": (q[2] if central is None else np.round(central, 5)).tolist(),
                "p5": q[0].tolist(), "p25": q[1].tolist(), "p75": q[3].tolist(), "p95": q[4].tolist()}

    def credit_rate(rates):
        return np.minimum(np.maximum(rates, 0.0) + a["loan_spread_annual"], a["legal_max_credit_rate"])

    short_rates = np.asarray([w.short_rate for w in worlds])
    return {
        "horizon": horizon, "n_worlds": len(worlds), "world_source": world_source(),
        "series": {
            "prices": band(np.asarray([w.price_index for w in worlds]) - 1, np.asarray(c.price_index) - 1),
            "wages": band(np.asarray([w.wage_index for w in worlds]) - 1, np.asarray(c.wage_index) - 1),
            "short_rate": band(short_rates, c.short_rate),
            "loan_rate": band(credit_rate(short_rates), credit_rate(c.short_rate)),
            "unemployment": band([w.unemployment for w in worlds]),
            "equity_return": band([w.equity_return for w in worlds], c.equity_return),
            **{f"fx_{currency.lower()}": band([w.fx[currency] for w in worlds], c.fx[currency])
               for currency in c.fx},
        },
        "provenance": PROVENANCE, "disclaimer": DISCLAIMER,
    }


@app.get("/world")
def world(horizon: int = 120, assumptions: Optional[str] = None):
    """Come cambia il mondo attorno alla persona: prezzi, salari, tasso del credito, disoccupazione.

    `assumptions` (JSON) carries the macro assumptions changed along a path, so the panel shows that path's world.
    """
    import json
    from engine.world import MACRO_KEYS
    if not 12 <= horizon <= 120:
        raise HTTPException(422, "horizon deve essere tra 12 e 120")
    try:
        given = json.loads(assumptions) if assumptions else {}
        if not isinstance(given, dict):
            raise ValueError
        given = {k: float(v) for k, v in given.items()}
    except (ValueError, TypeError):
        raise HTTPException(422, "assumptions must be a JSON object of numbers")
    ref = default_assumptions()
    changed = tuple(sorted((k, v) for k, v in _check_assumptions(given).items()
                           if k in MACRO_KEYS + _WORLD_KEYS and abs(v - ref[k]) > 1e-12))
    try:
        return _world_summary(horizon, changed)
    except ValueError as e:
        raise HTTPException(422, str(e))
    except FileNotFoundError as e:
        raise HTTPException(503, str(e))


@app.get("/decisions", response_model=list[Decision])
def decisions():
    return list(decision_catalog().values())


@app.post("/simulate", response_model=Trajectory)
def run_simulation(req: SimulateRequest):
    state = req.state()
    a = _check_assumptions(req.assumptions)
    world = dice = None
    if req.world is not None:
        if not 0 <= req.world < n_worlds():
            raise HTTPException(422, f"world must be between 0 and {n_worlds() - 1}")
        world = load_world(req.world, req.horizon)
        dice = Dice.roll(req.seed, req.world, req.horizon) if req.personal_events else None
    elif req.personal_events:
        raise HTTPException(422, "personal_events requires a simulated world index (world)")
    try:
        result = simulate(state, req.plan, world=world, assumptions=a, horizon=req.horizon, dice=dice)
        return result if state.identity.synthetic else result.model_copy(update=_profile_notice(state))
    except (KeyError, ValueError) as e:
        raise HTTPException(422, str(e))


class LimitText(BaseModel):
    text: str = Field(min_length=3, max_length=500)
    lang: str = Field("en", pattern=LANG_PATTERN)


@app.post("/limits")
def translate_limits(req: LimitText):
    """A limit in the person's words -> constraints a plan can carry. The engine checks them, never enforces them."""
    if not ai_available():
        raise HTTPException(503, "AI not configured: OPEN_ROUTER_KEY is missing")
    try:
        return {"limits": limits_ai.parse_limits(req.text.strip(), lang=req.lang)}
    except (LLMError, UnicodeError) as exc:
        raise HTTPException(502, "The limit could not be read. Try again in a moment.") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


class AttributionRequest(ProfileRequest):
    baseline: Plan
    plan: Plan
    assumptions: dict[str, float] = Field(default_factory=dict)
    horizon: int = Field(120, ge=1, le=120)
    until_month: Optional[int] = Field(None, ge=0, le=119, description="Explain the gap up to this month; empty = the end")


@app.post("/attribution")
def attribution(req: AttributionRequest):
    """Why a plan ends up apart from the baseline: the gap split by ledger line, as an exact accounting identity."""
    state = req.state()
    a = _check_assumptions(req.assumptions)
    try:
        base = simulate(state, req.baseline, assumptions=a, horizon=req.horizon)
        alt = simulate(state, req.plan, assumptions=a, horizon=req.horizon)
        return attribution_summary(base, alt, until_month=req.until_month)
    except (KeyError, ValueError) as e:
        raise HTTPException(422, str(e))


def _pack_plan(p: Plan, tr: Trajectory) -> dict:
    return {
        "constraints": [r.model_dump() for r in limits_engine.evaluate(tr, p.constraints)],
        "lending_checks": tr.lending_checks,
        "plan_id": p.id, "plan_name": p.name, "kpis": tr.kpis, "sustainable": tr.sustainable,
        "unsustainable_from": tr.unsustainable_from, "goal_status": tr.goal_status, "checks": tr.checks,
        "series": {
            "month": [m.month for m in tr.months],
            "net_worth": [m.net_worth for m in tr.months],
            "net_worth_real": [m.net_worth_real for m in tr.months],
            "cash": [m.cash for m in tr.months],
            "investments": [m.investments for m in tr.months],
            "debt": [m.debt for m in tr.months],
            "assets": [m.assets for m in tr.months],
            "loans": [m.loans for m in tr.months],
            "overdraft": [round(m.debt - m.loans, 2) for m in tr.months],
            "savings": [round(m.investments + m.pension, 2) for m in tr.months],
            "income_net": [m.income_net for m in tr.months],
            "expenses": [m.expenses for m in tr.months],
            "shortfall": [m.shortfall for m in tr.months],
            "dsr": [m.debt_service_ratio for m in tr.months],
            "critical": [m.in_credit or m.shortfall > 0 for m in tr.months],
        },
        "opening": {
            "cash": tr.opening["cash"],
            "debt": round(tr.opening["credit"] + tr.opening["fixed_debt"], 2),
            "assets": 0.0,
            "savings": round(tr.opening["investments"] + tr.opening["pension"], 2),
        },
        "events": [{"month": m.month, "text": e} for m in tr.months for e in m.events],
    }


def _deltas_vs_baseline(plans_out: list[dict]) -> dict[str, dict[str, Optional[float]]]:
    if len(plans_out) < 2:
        return {}
    b = plans_out[0]["kpis"]
    deltas: dict[str, dict[str, Optional[float]]] = {}
    for p in plans_out[1:]:
        k = p["kpis"]
        deltas[p["plan_id"]] = {
            "closing_net_worth_delta": round((k["closing_net_worth"] or 0) - (b["closing_net_worth"] or 0), 2),
            "closing_net_worth_real_delta": round((k.get("closing_net_worth_real") or 0) - (b.get("closing_net_worth_real") or 0), 2),
            "closing_cash_delta": round((k["closing_cash"] or 0) - (b["closing_cash"] or 0), 2),
            "min_liquid_wealth_delta": round((k["min_liquid_wealth"] or 0) - (b["min_liquid_wealth"] or 0), 2),
            "max_shortfall_delta": round((k.get("max_shortfall") or 0) - (b.get("max_shortfall") or 0), 2),
        }
    return deltas


@app.post("/compare")
def compare(req: CompareRequest):
    """Compare multiple plans in the central world with explicit counterfactual deltas."""
    state = req.state()
    a = _check_assumptions(req.assumptions)
    plans = req.plans or _default_plans()
    out = []
    start_month = ""
    try:
        for p in plans:
            tr = simulate(state, p, assumptions=a, horizon=req.horizon)
            start_month = tr.start_month
            out.append(_pack_plan(p, tr))
    except (KeyError, ValueError) as e:
        raise HTTPException(422, str(e))
    return {
        "profile_id": req.profile_id, "start_month": start_month, "horizon": req.horizon,
        "plans": out, "deltas_vs_baseline": _deltas_vs_baseline(out),
        **_profile_notice(state),
    }


@app.post("/futures")
def futures(req: FuturesRequest):
    """Simulate every plan across the same n macro worlds (Common Random Numbers)."""
    state = req.state()
    a = _check_assumptions(req.assumptions)
    try:
        r = run_many(state, req.plans or _default_plans(), n=req.n, horizon=req.horizon, assumptions=a,
                     personal_events=req.personal_events, seed=req.seed, monthly_ranges=req.monthly_ranges)
    except (KeyError, ValueError) as e:
        raise HTTPException(422, str(e))
    r.pop("final_by_world")
    r.pop("master_premium_by_world")
    r.update(_profile_notice(state))
    return r


@app.get("/breakeven/{profile_id}")
def breakeven(profile_id: str, horizon: int = 120):
    """Minimum master's salary premium where Master's matches Start Working in closing net worth."""
    b = breakeven_master_premium(_state(profile_id), horizon=horizon)
    ref = assumptions_registry()["salary_master_gross"].value
    return {"profile_id": profile_id, "horizon": horizon, "breakeven_premium": b,
            "breakeven_chf_per_year": None if b is None else round(ref * b),
            "assumed_premium": assumptions_registry()["master_premium"].value,
            "provenance": PROVENANCE, "disclaimer": DISCLAIMER}


class AskRequest(ProfileRequest):
    question: str = Field(min_length=3, max_length=500)
    horizon: int = Field(120, ge=12, le=120)
    explain: bool = True
    lang: str = Field("en", pattern=LANG_PATTERN, description="Language for explanation and fact labels")
    at_month: int = Field(0, ge=0, le=119, description="Month along the timeline where the choice occurs")
    base_actions: list[Action] = Field(default_factory=list, description="Existing branch actions to fork from")
    base_goals: list[Goal] = Field(default_factory=list, max_length=20, description="Goals already declared along the branch")
    base_limits: list[Constraint] = Field(default_factory=list, max_length=20, description="Limits already declared along the branch")
    assumptions: dict[str, float] = Field(default_factory=dict, description="Current UI slider assumption overrides")


@app.post("/ai/ask")
def ai_ask(req: AskRequest):
    """Natural language -> typed engine actions -> isolated counterfactual comparison -> grounded explanation."""
    import pandas as pd
    state = req.state()
    base_a = _check_assumptions(req.assumptions)
    tl = written_lang(req.lang)
    start_month = str(pd.Period(state.as_of[:7], "M") + 1)

    # Handle conceptual/jargon questions directly for non-finance users
    concept_reply = explainer.explain_concept(req.question, lang=tl)
    if concept_reply is not None:
        return {
            "question": req.question, "understood_as": "Financial concept explanation",
            "not_supported": "", "warnings": [], "assumptions": base_a, "at_month": req.at_month,
            "actions": [], "kept_actions": [], "ended": [], "plan": None, "comparison": None, "facts": [],
            "answer": {"text": concept_reply, "template": concept_reply, "facts_used": [], "attempts": 0, "mode": "concept_glossary", "usage": {}},
            **_profile_notice(state),
        }

    # Compose actions with the language model. No keyword fallback: a guessed plan would be worse than a clear error.
    if not ai_available():
        raise HTTPException(503, "AI not configured: OPEN_ROUTER_KEY is missing")
    try:
        it = composer.compose(
            req.question, state, start_month, at_month=req.at_month, base=req.base_actions,
            lang=req.lang, horizon=req.horizon, active_assumptions=base_a, base_goals=req.base_goals, base_limits=req.base_limits,
        )
    except LLMError as e:
        raise HTTPException(502, str(e))

    merged_a = {**base_a, **it["assumptions"]}
    a_all = {**default_assumptions(), **merged_a}
    a_all["salary_entry_gross"] = a_all["salary_master_gross"] * (1 - a_all["master_premium"])
    said = lambda acts: [describe(a, start_month, a_all, tl) for a in acts]  # noqa: E731
    out = {
        "question": req.question, "understood_as": it["understood_as"], "not_supported": it["not_supported"],
        "warnings": list(it["warnings"]), "assumptions": it["assumptions"], "at_month": req.at_month,
        "actions": said(it["new_actions"]), "kept_actions": said(it["kept_actions"]), "ended": it["ended"],
        "goals": [g.name for g in it.get("new_goals", [])], "limits": [c.label for c in it.get("new_limits", [])], "city": it.get("city", ""),
        **_profile_notice(state),
    }
    if not it["new_actions"] and not it["assumptions"] and not it["ended"] and not it.get("new_goals") and not it.get("new_limits"):
        msg = "The request did not match a simulatable financial change." if tl == "en" else "La richiesta non contiene modifiche simulabili."
        return {**out, "not_supported": it["not_supported"] or msg, "plan": None, "comparison": None, "facts": [], "answer": None}

    # Isolated counterfactual comparison:
    # - Baseline & 'before' run under current base_a (never silently mutated by the user's new assumption!)
    # - The asked plan runs under merged_a (even for assumption-only or end-all-actions queries!)
    base_plan = Plan(id="baseline", name="Carry on as today" if tl == "en" else "Continua come oggi")
    alt_plan = it["plan"]
    if not it["new_actions"] and not it["ended"] and it["assumptions"] and not alt_plan.actions:
        alt_plan = Plan(id="ask", name=alt_plan.name or ("Changed assumptions" if tl == "en" else "Ipotesi modificate"),
                        actions=list(req.base_actions), goals=alt_plan.goals, constraints=alt_plan.constraints)
    try:
        plans_out = [_pack_plan(base_plan, simulate(state, base_plan, assumptions=base_a, horizon=req.horizon))]
        if req.base_actions:
            before_plan = Plan(id="before", name="Plan before this change" if tl == "en" else "Piano prima di questa scelta",
                               actions=req.base_actions, goals=req.base_goals, constraints=req.base_limits)
            plans_out.append(_pack_plan(before_plan, simulate(state, before_plan, assumptions=base_a, horizon=req.horizon)))
        tr_alt = simulate(state, alt_plan, assumptions=merged_a, horizon=req.horizon)
        plans_out.append(_pack_plan(alt_plan, tr_alt))
    except (KeyError, ValueError) as e:
        raise HTTPException(422, str(e))

    cmp_ = {
        "profile_id": req.profile_id, "start_month": tr_alt.start_month, "horizon": req.horizon,
        "plans": plans_out, "deltas_vs_baseline": _deltas_vs_baseline(plans_out),
        **_profile_notice(state),
    }
    extra = [(f"Changed assumption: {k}" if tl == "en" else f"Ipotesi cambiata: {k}", f"{v:g}")
             for k, v in it["assumptions"].items()]
    extra += [(f"Plan input ({d['source_label']}): {d['name']}", d["value"])
              for d in out["actions"] if d["value"] and not d["value"][0].isdigit()]
    facts, notes = explainer.build_facts(cmp_, extra, lang=tl)
    if any(d["source"] == "estimate" for d in out["actions"]):
        notes.append("Some amounts are AI estimates that the user can edit." if tl == "en"
                     else "Alcuni importi del piano sono stime dell'IA modificabili dall'utente.")

    answer = None
    if req.explain:
        try:
            answer = explainer.explain(req.question, facts, notes, lang=req.lang)
        except LLMError as e:                  # engine numbers stay valid: summarise them without the model
            out["warnings"].append(f"LLM explanation unavailable ({e}); used deterministic grounded summary.")
            answer = explainer.deterministic_explain(cmp_, facts, notes, lang=tl)
    return {**out, "plan": alt_plan, "comparison": cmp_, "facts": facts, "answer": answer}


class PlanRequest(ProfileRequest):
    name: str = "Plan"
    actions: list[Action]
    describe_from: int = Field(0, ge=0, description="Descrive le azioni da questo indice in poi")
    lang: str = Field("en", pattern=LANG_PATTERN)
    horizon: int = Field(120, ge=12, le=120)


@app.post("/plan")
def run_plan(req: PlanRequest):
    """Simula una lista di azioni gia composte (es. dopo che la persona ha corretto i numeri stimati). Nessuna IA."""
    import pandas as pd
    from engine.language import validate
    state = req.state()
    head, tail = req.actions[:req.describe_from], req.actions[req.describe_from:]
    tail, warnings = validate(tail, state, req.horizon)
    cmp_ = compare(CompareRequest(profile_id=req.profile_id, personal_profile=req.personal_profile, horizon=req.horizon,
                                  plans=[Plan(id="ask", name=req.name[:60], actions=head + tail)]))
    a_all = default_assumptions()
    a_all["salary_entry_gross"] = a_all["salary_master_gross"] * (1 - a_all["master_premium"])
    start_month = str(pd.Period(state.as_of[:7], "M") + 1)
    return {"plan": cmp_["plans"][0], "actions": head + tail, "warnings": warnings,
            "described": [describe(a, start_month, a_all, written_lang(req.lang)) for a in tail],
            **_profile_notice(state)}


class ValidateRequest(ProfileRequest):
    actions: list[Action]
    horizon: int = Field(120, ge=12, le=120)


@app.post("/validate")
def validate_actions(req: ValidateRequest):
    """Check a list of actions against this profile before simulating it: what does not apply is dropped, with a reason."""
    from engine.language import validate
    kept, warnings = validate(req.actions, req.state(), req.horizon)
    return {"actions": kept, "warnings": warnings}


@app.get("/examples")
def get_examples(lang: str = "en"):
    """Example plans expressed in the engine's action language."""
    a_all = default_assumptions()
    a_all["salary_entry_gross"] = a_all["salary_master_gross"] * (1 - a_all["master_premium"])
    return [{"id": e["id"], "name": e["name"], "description": e["description"], "actions": e["actions"],
             "described": [describe(a, "2027-01", a_all, written_lang(lang)) for a in e["actions"]]} for e in examples().values()]


def _plan_of(ids: list[str]) -> Plan:
    unknown = sorted(set(ids) - set(decision_catalog()))
    if unknown:
        raise HTTPException(422, f"Unknown decisions: {unknown}")
    cat = decision_catalog()
    return Plan(id="+".join(ids) or "baseline", name=" + ".join(cat[i].name for i in ids) or "Carry on as today",
                decisions=[PlannedDecision(decision_id=i) for i in ids])


class SensitivityRequest(BaseModel):
    profile_id: str = "P00001"
    decisions: list[str] = Field(default_factory=lambda: ["master"])
    actions: list[Action] = Field(default_factory=list, description="Optional custom plan actions (overrides decisions)")
    compare_to: Optional[list[str]] = Field(default_factory=lambda: ["work_now"])
    assumptions: dict[str, float] = Field(default_factory=dict)
    metric: str = "closing_net_worth"
    horizon: int = Field(120, ge=12, le=120)


@app.post("/sensitivity")
def sensitivity(req: SensitivityRequest):
    """One-at-a-time sensitivity sweep showing which assumptions drive the outcome most (Jury Q1)."""
    plan = Plan(id="custom", name="Custom plan", actions=req.actions) if req.actions else _plan_of(req.decisions)
    cmp_plan = _plan_of(req.compare_to) if req.compare_to is not None else None
    try:
        return analysis.sensitivity(
            _state(req.profile_id), plan, cmp_plan, horizon=req.horizon,
            metric=req.metric, base_assumptions=_check_assumptions(req.assumptions),
        )
    except (KeyError, ValueError) as e:
        raise HTTPException(422, str(e))


class SolveRequest(BaseModel):
    profile_id: str = "P00001"
    decisions: list[str] = Field(default_factory=list)
    key: str
    goal_name: Optional[str] = None
    target: Optional[float] = None
    month_index: Optional[int] = Field(None, ge=0, le=119)
    assumptions: dict[str, float] = Field(default_factory=dict)


@app.post("/solve")
def solve(req: SolveRequest):
    """Backward goal-seeking: exact assumption value required to reach a target."""
    if (req.goal_name is None) == (req.target is None):
        raise HTTPException(422, "Specify exactly one of goal_name or target")
    try:
        return analysis.solve(_state(req.profile_id), _plan_of(req.decisions), req.key, goal_name=req.goal_name,
                              target=req.target, month_index=req.month_index, assumptions=_check_assumptions(req.assumptions))
    except (KeyError, ValueError, StopIteration) as e:
        raise HTTPException(422, f"Invalid solve request: {e}")


@app.get("/replay/{profile_id}")
def replay(profile_id: str):
    """Month-by-month twin state updating & surprise tracking over observed history."""
    _state(profile_id)
    return analysis.replay(profile_id)


@app.get("/export/{profile_id}")
def export_report_15(profile_id: str, decision_id: str = "master", horizon: int = 120):
    """15-field transparent Scenario Report matching docs/scenario-modelling.md §20."""
    state = _state(profile_id)
    base_plan = Plan(id="baseline", name="Carry on as today")
    alt_plan = _plan_of([decision_id]) if decision_id and decision_id != "baseline" else base_plan
    tr_base = simulate(state, base_plan, horizon=horizon)
    tr_alt = simulate(state, alt_plan, horizon=horizon)
    return {
        "scenario_id": decision_id or "baseline",
        "question": f"What if {state.identity.display_name} selects '{alt_plan.name}' vs. baseline?",
        "initial_state": {
            "profile_id": state.identity.profile_id, "age": state.identity.age,
            "city": state.identity.city, "as_of": state.as_of,
            "opening_buckets": tr_alt.opening,
        },
        "intervention": {"plan_id": alt_plan.id, "plan_name": alt_plan.name, "decisions": [d.model_dump() for d in alt_plan.decisions]},
        "baseline": {"plan_id": base_plan.id, "closing_net_worth": tr_base.kpis["closing_net_worth"],
                     "closing_net_worth_real": tr_base.kpis["closing_net_worth_real"]},
        "time_horizon": f"{horizon} months ({tr_alt.start_month} onward)",
        "currency": state.identity.currency,
        "jurisdiction": f"{state.identity.country}-{state.identity.canton}",
        "assumptions": tr_alt.assumptions_used,
        "model": "Deterministic monthly cash-flow, balance-sheet, Swiss social/BVG/tax & amortizing-debt twin engine",
        "constraints": {"credit_cap_chf": tr_alt.assumptions_used.get("credit_cap_chf"),
                        "cash_buffer_months": tr_alt.assumptions_used.get("cash_buffer_months"),
                        "max_dsr": default_assumptions().get("max_dsr", 0.35)},
        "outputs": {
            "kpis": tr_alt.kpis,
            "sustainable": tr_alt.sustainable,
            "unsustainable_from": tr_alt.unsustainable_from,
            "goal_status": tr_alt.goal_status,
            "delta_closing_net_worth": round((tr_alt.kpis["closing_net_worth"] or 0) - (tr_base.kpis["closing_net_worth"] or 0), 2),
        },
        "uncertainty": {"world_source": world_source(), "available_worlds": n_worlds(),
                        "note": "Call POST /futures for multi-world conditional percentiles and POST /sensitivity for tornado drivers."},
        "validation": tr_alt.checks,
        "limitations": LIMITATIONS,
        "provenance": PROVENANCE,
        "attribution": ATTRIBUTION,
        "disclaimer": DISCLAIMER,
    }


@lru_cache(maxsize=1)
def _validation() -> dict:
    return {
        "reconciliation": reconcile_summary(reconcile_all()),
        "backtest": analysis.backtest(),
        "engine_checks": ["cash_identity", "net_worth_identity", "non_negative", "finite", "shortfall_only_at_cap"],
        "provenance": PROVENANCE,
        "attribution": ATTRIBUTION,
        "disclaimer": DISCLAIMER,
        "limitations": LIMITATIONS,
        "notes": [
            "Reconciliation: monthly totals derived from synthetic transactions match provided synthetic cash balances across all 1,200 profiles.",
            "Backtest: twin calibrated on first 12 months and evaluated against observed closing cash 12 months later.",
            "Engine invariants run on every month of every trajectory and are returned in `checks`.",
            "Backtest validates observed cash-flow rhythm, not future decisions or macro worlds.",
        ],
    }


@app.get("/validation")
def validation():
    """Live calculation verification summary (first call ~10s, then cached in memory)."""
    return _validation()


class BreakevenRequest(BaseModel):
    assumptions: dict[str, float] = Field(default_factory=dict)
    horizon: int = Field(120, ge=12, le=120)


@app.post("/solve_breakeven")
def solve_breakeven(profile_id: str, req: BreakevenRequest):
    """Break-even master's premium under current user assumptions."""
    a = {k: v for k, v in _check_assumptions(req.assumptions).items() if k != "master_premium"}
    return {"breakeven_premium": breakeven_master_premium(_state(profile_id), horizon=req.horizon, assumptions=a),
            "provenance": PROVENANCE, "disclaimer": DISCLAIMER}


_WEB = Path(__file__).resolve().parent.parent / "web" / "index.html"


@app.get("/ubsplore-mark.svg", include_in_schema=False)
def brand_mark():
    return FileResponse(_WEB.parent.parent / "src/ui/public/ubsplore-mark.svg", media_type="image/svg+xml")


_UI = _WEB.parent.parent / "src" / "ui" / "dist"      # built with: cd src/ui && npm run build


@app.get("/", include_in_schema=False)
def ui():
    """The React interface when it has been built; otherwise the earlier single-page one."""
    built = _UI / "index.html"
    return FileResponse(built if built.exists() else _WEB)


@app.get("/legacy", include_in_schema=False)
def ui_legacy():
    """The earlier single-page interface."""
    return FileResponse(_WEB)


@app.get("/map", include_in_schema=False)
def ui_map():
    """Variante a sola mappa (senza la partita anno per anno)."""
    return FileResponse(_WEB.with_name("map.html"))


@app.get("/classic", include_in_schema=False)
def ui_classic():
    """La pagina precedente: confronto con cursori, futuri, ipotesi, fiducia."""
    return FileResponse(_WEB.with_name("classic.html"))


# Everything else the React build needs (scripts, tiles, images). Registered last: every route above wins.
from fastapi.staticfiles import StaticFiles  # noqa: E402

app.mount("/", StaticFiles(directory=_UI, check_dir=False), name="ui")
