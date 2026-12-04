"""Motore deterministico: simulate(stato, piano, mondo) -> traiettoria mese per mese.

Funzione pura: stessi ingressi, stesso risultato. Ogni mese:
  1. entrate (stipendi lordi -> trattenute -> netto; entrate osservate gia nette)
  2. imposte, spese (indicizzate ai prezzi), interessi, movimenti una tantum
  3. rendimenti di investimenti e previdenza
  4. cascata di liquidita: vendita investimenti -> credito fino al tetto -> piano non sostenibile
  5. rimborso del credito con la liquidita oltre la riserva
  6. controlli: identita di cassa, identita del patrimonio, nessun valore negativo o mancante
"""
from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field
from typing import Optional

import pandas as pd

from contracts.models import Action, Decision, Effect, MonthLedger, Plan, Trajectory, TwinState, World
from .registry import decision_catalog, default_assumptions, effective_tax_rate
from .world import central_world, shifted_world

EPS = 1e-6


RENT_CATEGORIES = {"housing_rent", "rent"}      # voci trattate come canone di contratto


@dataclass
class _Line:
    category: str
    essential: bool
    monthly: float = 0.0                 # ritmo mensile ai prezzi di partenza
    months: tuple = ()                   # mesi dell'anno per le voci a data fissa
    per_occurrence: float = 0.0
    currency: str = "CHF"
    label: str = ""
    start: int = 0
    end: Optional[int] = None
    index: str = "prices"                # prices | wages | none
    cond: str = "always"
    observed: bool = False               # entrata presa dallo storico della persona (non creata da un'azione)


@dataclass
class _Job:
    label: str
    gross_annual: float
    growth_real: float
    currency: str
    tax_region: str
    start: int
    end: Optional[int] = None
    replaces: tuple = ()
    status: str = "waiting"              # waiting | employed | unemployed
    exp: int = 0                         # mesi di esperienza in questo impiego
    last_real_gross: float = 0.0         # ultimo lordo mensile ai valori di oggi (valuta locale)
    benefit_left: int = 0
    waited: int = 0
    luck: bool = True                    # falso se lo stipendio l'ha detto la persona: e un fatto, non oscilla
    secured: bool = False                # posto gia ottenuto: nessuna ricerca all'inizio (puo comunque essere perso dopo)


@dataclass
class Dice:
    """Dadi lanciati in anticipo per un mondo: uguali per tutti i piani (numeri casuali comuni)."""
    find: list                           # uniformi, uno al mese: trovare lavoro
    loss: list                           # perdere il lavoro
    unexp: list                          # imprevisto si/no
    amt: list                            # quale importo osservato
    z_salary: float                      # fortuna/talento: sposta lo stipendio d'ingresso
    z_premium: float = 0.0               # incertezza sul vantaggio del master (indipendente)

    @staticmethod
    def roll(seed: int, world_index: int, horizon: int) -> "Dice":
        import numpy as np
        rng = np.random.default_rng([seed, world_index])
        u = rng.random((4, horizon))
        return Dice(u[0].tolist(), u[1].tolist(), u[2].tolist(), u[3].tolist(),
                    float(rng.standard_normal()), float(rng.standard_normal()))


@dataclass
class _Mod:
    op: str                              # set | scale | remove
    category: str
    value: float
    currency: str
    start: int
    end: Optional[int]
    decision: str = ""
    scope: str = "expense"               # expense | income | jobs
    cond: str = "always"


@dataclass
class _Compiled:
    lines: list = field(default_factory=list)
    net_incomes: list = field(default_factory=list)
    jobs: list = field(default_factory=list)
    mods: list = field(default_factory=list)
    one_offs: list = field(default_factory=list)       # (t, amount, label, currency)
    pension_withdrawals: list = field(default_factory=list)  # (t, amount, label, currency)
    investments: list = field(default_factory=list)    # (start, end, amount, condition)
    loans: list = field(default_factory=list)          # dict: label, principal, rate, term, start, balance, payment
    assets: list = field(default_factory=list)         # dict: label, price, rate, start, end, value
    used: dict = field(default_factory=dict)


def _active(start: int, end: Optional[int], t: int) -> bool:
    return t >= start and (end is None or t < end)


def _bvg_employee_monthly(gross_annual_today: float, age: int, a: dict) -> float:
    """Previdenza professionale obbligatoria (LPP): quota mensile del dipendente, ai valori di oggi.

    Salario coordinato = lordo (fino al limite superiore) - deduzione di coordinamento.
    Accredito per fascia d'eta, pagato a meta dal dipendente e a meta dal datore di lavoro.
    """
    if age < a["pension_start_age"] or age >= 65 or gross_annual_today < a["bvg_entry_threshold"]:
        return 0.0
    coord = max(min(gross_annual_today, a["bvg_max_salary"]) - a["bvg_coordination_deduction"], a["bvg_min_coordinated"])
    band = "25_34" if age < 35 else "35_44" if age < 45 else "45_54" if age < 55 else "55_65"
    return coord * a[f"bvg_credit_{band}"] / 2 / 12


def _lending_check(asset: dict, price: float, loans: list, flows: dict, a: dict, month: str) -> Optional[dict]:
    """How a Swiss bank would look at a purchase financed with a mortgage. Information only: nothing is blocked.

    A mortgage here is a loan drawn with the purchase that is interest-only or runs for ten years or more.
    Two rules of practice: own funds of at least a fifth of the price, and a yearly cost (interest at the bank's
    notional rate, upkeep, capital repayment) of at most a third of gross income.
    """
    loans = [L for L in loans if L["balance"] > EPS]
    if not any(L.get("amortization") == "interest_only" or L.get("term", 0) >= 120 for L in loans):
        return None
    debt = sum(L["balance"] for L in loans)
    repay = sum(L["balance"] / max(L.get("term", 12), 1) * 12 for L in loans if L.get("amortization") != "interest_only")
    cost = debt * a["mortgage_imputed_rate"] + price * a["home_maintenance_rate"] + repay
    # Gross income this month: salaries are booked gross; observed income is net, so its gross is an estimate.
    gross = sum(v for k, v in flows.items() if k.startswith("gross:"))
    net = sum(v for k, v in flows.items() if k.startswith(("income:", "benefit:")))
    est = net / 0.85 if net > 0 else 0.0
    for _ in range(8 if net > 0 else 0):
        est = net / max(1 - a["social_contribution_rate"] - effective_tax_rate("CH-VD", est * 12) * a["tax_rate_scale"], 0.4)
    income = (gross + est) * 12
    ratio = cost / income if income > EPS else None
    own = 1 - debt / price if price > EPS else 0.0
    return {
        "asset": asset["label"], "month": month, "price": round(price, 2), "mortgage": round(debt, 2),
        "own_funds_share": round(own, 4), "min_own_funds_share": a["mortgage_min_equity_share"],
        "own_funds_met": own + 1e-9 >= a["mortgage_min_equity_share"],
        "yearly_cost": round(cost, 2), "gross_income_yearly": round(income, 2), "income_estimated": net > 0,
        "cost_share": None if ratio is None else round(ratio, 4), "max_cost_share": a["mortgage_affordability_max"],
        "affordable": ratio is not None and ratio <= a["mortgage_affordability_max"] + 1e-9,
        "provenance": "calculated",
    }


def retirement_month(state: TwinState, a: dict[str, float], explicit: bool) -> Optional[int]:
    """Month of the simulation in which this person stops working, or None if that is not ahead of them.

    People do not all retire at the same age: unless the age is stated for this plan, each profile has its own
    indicative age within +/- retirement_age_spread years of the reference age, fixed for that profile.
    Someone already retired, or already past their retirement age and still working, is left as observed.
    """
    if state.identity.employment_status == "retired":
        return None
    age = a["retirement_age"]
    if not explicit and state.identity.synthetic:
        u = int(hashlib.sha256(state.identity.profile_id.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
        age += (2.0 * u - 1.0) * a["retirement_age_spread"]
    t = round((age - state.identity.age) * 12)
    return t if t > 0 else None


def _resolve(e: Effect, a: dict[str, float], used: dict) -> Effect:
    data = e.model_dump()
    for fld, ref in e.refs.items():
        key = ref.lstrip("@")
        if key not in a:
            raise KeyError(f"Ipotesi sconosciuta: {key}")
        used[key] = a[key]
        data[fld] = int(a[key]) if fld in ("start", "end") else a[key]
    return Effect(**data)


def _resolve_action(x: Action, a: dict[str, float], used: dict) -> Action:
    data = x.model_dump()
    for fld, ref in x.refs.items():
        key = ref.lstrip("@")
        if key not in a:
            raise KeyError(f"Ipotesi sconosciuta: {key}")
        used[key] = a[key]
        data[fld] = int(a[key]) if fld in ("start", "end", "term_months") else a[key]
    return Action(**data)


def _compile_action(c: _Compiled, x: Action, income_categories: set) -> None:
    """Traduce un'azione nelle strutture interne. Qui non c'e nessun caso speciale per 'master' o 'estero'."""
    s = x.offset + x.start
    en = None if x.end is None else x.offset + x.end
    if x.kind == "flow":
        amt = float(x.amount or 0.0)
        if x.cadence == "once":
            c.one_offs.append((s, amt if x.direction == "in" else -amt, x.label or "Una tantum", x.currency))
            return
        cat = x.category or ("extra_income" if x.direction == "in" else "other")
        line = _Line(cat, x.essential, currency=x.currency, label=x.label, start=s, end=en,
                     index=x.index, cond=x.condition)
        if x.cadence == "yearly":
            line.months, line.per_occurrence = tuple(x.months or [1]), amt
        else:
            line.monthly = amt
        if x.direction == "in":
            c.net_incomes.append(line)
            income_categories.add(cat)
        else:
            c.lines.append(line)
    elif x.kind == "job":
        c.jobs.append(_Job(x.label or "Impiego", float(x.gross_annual or 0.0) * x.share, x.growth_real,
                           x.currency, x.tax_region, s, en, tuple(x.replaces),
                           luck=x.sources.get("gross_annual") != "user", secured=x.secured))
    elif x.kind == "change":
        scope = ("jobs" if x.target == "jobs" else "income" if x.target in income_categories
                 else "debt" if x.target == "debts" or (x.target or "").startswith("L-") else "expense")
        op = {"stop": "remove", "scale": "scale", "set": "set"}[x.op or "scale"]
        value = float(x.amount or 0.0) if op == "set" else float(x.factor if x.factor is not None else 1.0)
        c.mods.append(_Mod(op, x.target or "*", value, x.currency, s, en, "", scope, x.condition))
    elif x.kind == "transfer" and x.target == "from_pension":     # one-off: pension savings paid out to the account
        c.pension_withdrawals.append((s, float(x.amount or 0.0), x.label or "Pension withdrawal", x.currency))
    elif x.kind == "transfer":
        c.investments.append((s, en, float(x.amount or 0.0), x.condition, x.currency))
    elif x.kind == "loan":
        p, r, n = float(x.amount or 0.0), float(x.rate or 0.0), max(int(x.term_months or 12), 1)
        pay = p / n if abs(r) < 1e-12 else p * (r / 12) / (1 - (1 + r / 12) ** -n)
        c.loans.append({"label": x.label or "Loan", "principal": p, "rate": r, "term": n, "start": s, "end": en,
                        "amortization": x.amortization, "rate_basis": x.rate_basis, "drawn_chf": 0.0,
                        "balance": 0.0, "payment": pay, "currency": x.currency, "opening": False})
    elif x.kind == "asset":
        c.assets.append({"label": x.label or "Asset", "price": float(x.amount or 0.0), "rate": float(x.rate or 0.0),
                         "start": s, "end": en, "value": 0.0, "currency": x.currency,
                         "purchase_cost_rate": float(x.purchase_cost_rate or 0.0), "upkeep_rate": float(x.upkeep_rate or 0.0)})


def _compile(state: TwinState, plan: Plan, a_base: dict, catalog: dict[str, Decision]) -> _Compiled:
    c = _Compiled()
    for x in state.expenses:
        if x.kind == "scheduled":
            c.lines.append(_Line(x.category, bool(x.essential), months=tuple(x.schedule_months),
                                 per_occurrence=x.amount_per_occurrence_chf or 0.0))
        else:
            c.lines.append(_Line(x.category, bool(x.essential), monthly=x.monthly_chf))
    for x in state.income:
        if x.kind == "scheduled":
            per_occ = x.amount_per_occurrence_chf or 0.0
            n_sched = max(len(x.schedule_months), 1)
            if x.occurrences_per_year is not None and x.occurrences_per_year < n_sched:
                per_occ = per_occ * (x.occurrences_per_year / n_sched)
            c.net_incomes.append(_Line(x.category, True, months=tuple(x.schedule_months),
                                       per_occurrence=per_occ, index="wages", observed=True))
        else:
            c.net_incomes.append(_Line(x.category, True, monthly=x.monthly_chf, index="wages", observed=True))
    income_categories = {x.category for x in state.income}

    for pd_ in plan.decisions:
        if pd_.decision_id not in catalog:
            raise KeyError(f"Decisione sconosciuta: {pd_.decision_id}")
        a = {**a_base, **pd_.overrides}
        t0 = pd_.start_month
        for raw in catalog[pd_.decision_id].effects:
            e = _resolve(raw, a, c.used)
            s = t0 + e.start
            en = None if e.end is None else t0 + e.end
            if e.type == "add_job":
                c.jobs.append(_Job(e.label or "Impiego", float(e.gross_annual) * (e.factor if e.factor is not None else 1.0), e.growth_real,
                                   e.currency, e.tax_region, s, en, tuple(e.replaces)))
            elif e.type == "stop_income":
                for inc in c.net_incomes:
                    if inc.category == e.category:
                        inc.end = s
            elif e.type == "set_expense":
                c.mods.append(_Mod("set", e.category, float(e.amount), e.currency, s, en, pd_.decision_id))
            elif e.type == "scale_expense":
                c.mods.append(_Mod("scale", e.category, float(e.factor), "CHF", s, en, pd_.decision_id))
            elif e.type == "remove_expense":
                c.mods.append(_Mod("remove", e.category, 0.0, "CHF", s, en, pd_.decision_id))
            elif e.type == "add_expense":
                c.lines.append(_Line(e.category, bool(e.essential), monthly=float(e.amount),
                                     currency=e.currency, label=e.label, start=s, end=en))
            elif e.type == "schedule_expense":
                c.lines.append(_Line(e.category, bool(e.essential), months=tuple(e.months),
                                     per_occurrence=float(e.amount), currency=e.currency,
                                     label=e.label, start=s, end=en))
            elif e.type == "one_off":
                amt = float(e.amount) * (e.factor if e.factor is not None else 1.0)
                c.one_offs.append((s, amt, e.label or "Una tantum", e.currency))
            elif e.type == "monthly_investment":
                c.investments.append((s, en, float(e.amount), "always", e.currency))
    for raw_action in plan.actions:
        _compile_action(c, _resolve_action(raw_action, a_base, c.used), income_categories)
    return c


def simulate(
    state: TwinState,
    plan: Plan,
    world: Optional[World] = None,
    assumptions: Optional[dict[str, float]] = None,
    horizon: int = 120,
    catalog: Optional[dict[str, Decision]] = None,
    dice: Optional[Dice] = None,
) -> Trajectory:
    ref = default_assumptions()
    a = {**ref, **(assumptions or {}), **plan.overrides}
    # stipendio senza master = stipendio con master x (1 - vantaggio del master); il vantaggio e incerto
    premium = a["master_premium"] + (a["master_premium_sd"] * dice.z_premium if dice is not None else 0.0)
    premium = min(max(premium, -0.05), 0.40)
    a["master_premium_drawn"] = premium
    a["salary_entry_gross"] = a["salary_master_gross"] * (1 - premium)
    catalog = catalog or decision_catalog()
    world = central_world(horizon, a) if world is None else shifted_world(world, a, ref)
    if world.horizon < horizon:
        raise ValueError("Il mondo e piu corto dell'orizzonte richiesto")
    c = _compile(state, plan, a, catalog)

    start = pd.Period(state.as_of[:7], "M") + 1
    cash = state.buckets.cash.value
    inv = state.buckets.investments.value
    pension = state.buckets.pension.value
    # Amortize opening synthetic-liabilities.csv debts explicitly (CSV monthly_payment_chf=0 is an opening snapshot)
    default_term = max(int(a.get("existing_debt_term_months", 60)), 1)
    for d in state.buckets.debts:
        p0 = float(d.principal_chf)
        if p0 <= EPS:
            continue
        r0 = float(d.annual_interest_rate or 0.0)
        if d.monthly_payment_chf and d.monthly_payment_chf > p0 * r0 / 12 + EPS:
            pay0 = float(d.monthly_payment_chf)
        else:
            pay0 = p0 / default_term if abs(r0) < 1e-12 else p0 * (r0 / 12) / (1 - (1 + r0 / 12) ** -default_term)
        c.loans.append({
            "label": d.liability_id, "principal": p0, "rate": r0, "start": -1, "end": None,
            "balance": p0, "payment": pay0, "currency": "CHF", "opening": True,
        })
    credit = 0.0
    for adj in state.opening_adjustments:      # D6: il rosso osservato diventa un prestito esplicito
        credit += adj.principal_chf
        cash += adj.principal_chf
    opening = {"cash": cash, "investments": inv, "pension": pension, "credit": credit,
               "fixed_debt": sum(d.principal_chf for d in state.buckets.debts)}

    # un rosso osservato gia oltre il tetto non viene cancellato: semplicemente non si puo piu attingere
    cap = max(a["credit_cap_chf"], credit)
    max_dsr = float(a.get("max_dsr", 0.35))
    cut = a["stress_discretionary_cut"]
    p_unexp = state.unexpected.monthly_probability * state.unexpected.mean_chf * a["include_expected_unexpected"]
    if dice is not None:
        p_unexp = 0.0                    # con i dadi gli imprevisti accadono davvero, non come media
    replaced: set = set()
    salary_factor = math.exp(a["salary_sigma"] * dice.z_salary) if dice is not None else 1.0
    months_unemployed = months_searching = 0
    # Chi oggi ha un lavoro dipendente puo perderlo anche se "continua come oggi": stesse regole e stessi dadi
    # dei lavori creati da un'azione. Solo nei mondi con i dadi; lo stipendio osservato e gia netto, quindi
    # l'indennita e la stessa quota applicata al netto (semplificazione).
    obs_risk = dice is not None and state.identity.employment_status in ("employed", "part_time")
    obs_status, obs_benefit = "employed", 0
    # Pensionamento: il reddito da lavoro (stipendi dei lavori e entrate osservate) finisce e lo sostituisce una
    # rendita. Le entrate aggiunte con un'azione (un affitto incassato, una rendita dichiarata) continuano.
    retire_t = retirement_month(state, a, "retirement_age" in {**(assumptions or {}), **plan.overrides})
    a["retirement_age_used"] = state.identity.age + retire_t / 12 if retire_t is not None else a["retirement_age"]
    earned_real: list[float] = []        # reddito netto da lavoro, mese per mese, ai prezzi di partenza
    lending_checks: list[dict] = []
    pension_real = 0.0
    months: list[MonthLedger] = []
    failed: list[str] = []
    n_checks = 0
    unsustainable_from: Optional[str] = None
    totals = {"interest": 0.0, "tax": 0.0, "months_in_credit": 0, "months_dsr_breach": 0}

    for t in range(horizon):
        per = start + t
        cal_m = per.month
        age = state.identity.age + t // 12
        P, W = world.price_index[t], world.wage_index[t]

        def fx(cur: str) -> float:
            if cur == "CHF":
                return 1.0
            if cur not in world.fx:
                raise ValueError(f"Unsupported currency in world '{world.id}': {cur}")
            return world.fx[cur][t]

        loans0 = sum(L["balance"] for L in c.loans)
        assets0 = sum(A["value"] for A in c.assets)
        idx = {"prices": P, "wages": W, "none": 1.0}
        # L'affitto e un importo di contratto: resta fermo durante l'anno e scatta una volta l'anno,
        # recuperando solo una quota dell'inflazione accumulata (ipotesi rent_inflation_passthrough).
        idx["rent"] = 1.0 + a["rent_inflation_passthrough"] * (world.price_index[t - t % 12] - 1.0)
        nw0 = cash + inv + pension + assets0 - credit - loans0
        cash0 = cash
        flows: dict[str, float] = {}
        transfers: dict[str, float] = {}
        non_cash: dict[str, float] = {}
        events: list[str] = []
        in_credit_start = credit > EPS

        def add(d: dict, k: str, v: float) -> None:
            if abs(v) > 1e-12:
                d[k] = d.get(k, 0.0) + v

        retired = retire_t is not None and t >= retire_t
        if retire_t is not None and t == retire_t:
            last = earned_real[-12:]
            pension_real = a["retirement_income_rate"] * max(sum(last) / len(last), 0.0) if last else 0.0
            events.append(f"Retirement: work income ends, pension of {pension_real * P:,.0f} CHF a month")

        # 0. stato dei lavori: ricerca, impiego, perdita del lavoro
        u_ratio = (world.unemployment[t] / a["unemployment_ref"]) if world.unemployment else 1.0
        job_mods = [m for m in c.mods if m.scope == "jobs" and _active(m.start, m.end, t)]
        # una modifica ai "lavori" riguarda quelli che esistevano gia quando la modifica comincia:
        # "metto in pausa il lavoro e faccio uno stage" non deve fermare anche lo stage
        stopped = lambda j: any(m.op == "remove" and j.start < m.start for m in job_mods)  # noqa: E731
        scale_of = lambda j: math.prod(m.value for m in job_mods if m.op == "scale" and j.start < m.start)  # noqa: E731
        for j in c.jobs:
            if retired or not _active(j.start, j.end, t) or stopped(j):
                continue
            if j.status != "employed":
                p_find = (1.0 if dice is None or (j.secured and j.status == "waiting")
                          else min(1.0, a["job_find_monthly"] / u_ratio))
                if p_find >= 1.0 or dice.find[t] < p_find:
                    if j.waited:
                        events.append(f"{j.label}: lavoro trovato dopo {j.waited} mesi")
                    j.status, j.waited = "employed", 0
                else:
                    j.waited += 1
                    if j.status == "waiting":
                        months_searching += 1
                    else:
                        months_unemployed += 1
            elif dice is not None and dice.loss[t] < a["job_loss_monthly"] * u_ratio:
                j.status, j.waited, j.benefit_left = "unemployed", 1, int(a["ui_max_months"])
                months_unemployed += 1
                events.append(f"{j.label}: lavoro perso")

        # un lavoro sostituisce le entrate di prima solo finche esiste: se ha una data di fine e nessun altro
        # lavoro le sostituisce, le entrate di prima riprendono (prima restavano spente per sempre)
        was = replaced
        replaced = {r for j in c.jobs if j.status != "waiting" and _active(j.start, j.end, t) for r in j.replaces}
        for r in sorted(() if retired else was - replaced):
            events.append(f"{r}: riprende dopo la fine del lavoro che la sostituiva")

        obs_factor = 1.0
        if obs_risk and not retired:
            live = any(i.observed and not i.months and _active(i.start, i.end, t) and i.category not in replaced
                       and not any(m.scope == "income" and m.category == i.category and m.op == "remove"
                                   and _active(m.start, m.end, t) for m in c.mods) for i in c.net_incomes)
            if not live:
                obs_status, obs_benefit = "employed", 0          # quel lavoro non c'e piu: niente da perdere
            elif obs_status == "employed":
                if dice.loss[t] < a["job_loss_monthly"] * u_ratio:
                    obs_status, obs_benefit = "unemployed", int(a["ui_max_months"])
                    events.append("Lavoro attuale perso")
            elif dice.find[t] < min(1.0, a["job_find_monthly"] / u_ratio):
                obs_status = "employed"
                events.append("Lavoro ritrovato allo stipendio di prima")
            if live and obs_status == "unemployed":
                months_unemployed += 1
                obs_factor = a["ui_replacement"] if obs_benefit > 0 else 0.0
                obs_benefit = max(obs_benefit - 1, 0)

        unemployed_now = not retired and (any(j.status == "unemployed" and _active(j.start, j.end, t) for j in c.jobs)
                                          or (obs_risk and obs_status == "unemployed"))

        def cond_ok(cond: str) -> bool:
            return (cond == "always" or (cond == "while_in_debt" and in_credit_start)
                    or (cond == "while_debt_free" and not in_credit_start)
                    or (cond == "while_unemployed" and unemployed_now))

        # 1. entrate nette (osservate o aggiunte), indicizzate
        other_income = 0.0                   # entrate aggiunte da un'azione: non sono reddito da lavoro
        for inc in c.net_incomes:
            if not _active(inc.start, inc.end, t) or inc.category in replaced or not cond_ok(inc.cond):
                continue
            if retired and inc.observed:
                continue
            ims = [m for m in c.mods if m.scope == "income" and m.category == inc.category
                   and _active(m.start, m.end, t) and cond_ok(m.cond)]
            if any(m.op == "remove" for m in ims):
                continue
            amt = inc.per_occurrence if (inc.months and cal_m in inc.months) else (0.0 if inc.months else inc.monthly)
            cur = inc.currency
            for m in ims:
                if m.op == "set" and not inc.months:
                    amt, cur = m.value, m.currency
            for m in ims:
                if m.op == "scale":
                    amt *= m.value
            if inc.observed and obs_factor != 1.0:
                amt *= 0.0 if inc.months else obs_factor         # senza lavoro: indennita, nessun bonus
            add(flows, f"income:{inc.category}", amt * fx(cur) * idx[inc.index])
            if not inc.observed:
                other_income += amt * fx(cur) * idx[inc.index]
        if retired:
            add(flows, "income:pension", pension_real * P)

        # 1b. stipendi lordi -> trattenute -> imposte
        to_pension = 0.0
        for j in c.jobs:
            active_job = _active(j.start, j.end, t) and not stopped(j)
            has_benefit = (j.status == "unemployed" and j.benefit_left > 0)
            if retired or (not active_job and not has_benefit) or j.status == "waiting":
                continue
            working = j.status == "employed" and active_job
            if working:
                j.last_real_gross = j.gross_annual * (salary_factor if j.luck else 1.0) / 12 * (1 + j.growth_real) ** (j.exp / 12)
                gross_local = j.last_real_gross * W
                j.exp += 1
            elif j.benefit_left > 0:
                gross_local = j.last_real_gross * a["ui_replacement"] * W
                j.benefit_left -= 1
            else:
                continue
            gross = gross_local * scale_of(j) * fx(j.currency)
            add(flows, f"gross:{j.label}" if working else "benefit:unemployment", gross)
            if j.tax_region.startswith("CH"):
                add(flows, "social_contributions", -gross * a["social_contribution_rate"])
                ee = _bvg_employee_monthly(gross * 12 / W, age, a) * W if working else 0.0
                if ee > 0:
                    to_pension += ee
                    add(non_cash, "pension_employer", ee)
                rate = effective_tax_rate(j.tax_region, gross * 12 / P) * a["tax_rate_scale"]
                add(flows, "income_tax", -gross * rate)
            else:
                add(flows, "deductions_abroad", -gross * a["abroad_deduction_rate"])

        # 2. spese
        def mods_for(ln: _Line):
            return [m for m in c.mods if m.scope == "expense" and _active(m.start, m.end, t) and cond_ok(m.cond)
                    and (m.category in (ln.category, "*") or (m.category == "non_essential" and not ln.essential))]

        exp_total = 0.0
        for ln in c.lines:
            if not _active(ln.start, ln.end, t) or not cond_ok(ln.cond):
                continue
            ms = mods_for(ln)
            if any(m.op == "remove" and m.category != "*" for m in ms):
                continue
            base = ln.per_occurrence if (ln.months and cal_m in ln.months) else (0.0 if ln.months else ln.monthly)
            cur = ln.currency
            sets = [m for m in ms if m.op == "set" and m.category == ln.category]
            if sets and not ln.months:
                base, cur = sets[-1].value, sets[-1].currency
            for m in ms:
                if m.op == "scale" and (m.category != "*" or not sets):
                    base *= m.value
            amt = base * fx(cur) * idx["rent" if ln.index == "prices" and ln.category in RENT_CATEGORIES else ln.index]
            if cut > 0 and in_credit_start and not ln.essential:
                amt *= 1 - cut
            add(flows, f"expense:{ln.category}", -amt)
            exp_total += amt
        if cut > 0 and in_credit_start:
            events.append(f"Spese non essenziali ridotte del {cut:.0%} (credito aperto)")
        if p_unexp > 0:
            add(flows, "expense:unexpected_provision", -p_unexp * P)
            exp_total += p_unexp * P

        if dice is not None and state.unexpected.amounts_chf and dice.unexp[t] < state.unexpected.monthly_probability:
            obs = state.unexpected.amounts_chf
            hit = obs[min(int(dice.amt[t] * len(obs)), len(obs) - 1)] * P
            add(flows, "expense:unexpected", -hit)
            exp_total += hit
            events.append(f"Spesa imprevista: {hit:,.0f} CHF")

        for (tt, amt, label, cur1) in c.one_offs:
            if tt == t:
                add(flows, f"one_off:{label}", amt * fx(cur1))
                events.append(f"{label}: {amt * fx(cur1):,.0f} CHF")

        # interessi & ammortamento prestiti (inclusi i debiti d'apertura di synthetic-liabilities.csv)
        rate_c = min(max(world.short_rate[t], 0.0) + a["loan_spread_annual"], a["legal_max_credit_rate"])
        credit_interest = credit * rate_c / 12
        add(flows, "interest:credit", -credit_interest)
        # Early lump-sum payoff of opening CSV debts: change target "debts" (all) or liability_id, op stop
        for m in c.mods:
            if m.scope == "debt" and m.op == "remove" and m.start == t:
                for L in c.loans:
                    if L.get("opening") and L["balance"] > EPS and m.category in ("debts", L["label"]):
                        add(transfers, "debt_repay", L["balance"])
                        events.append(f"{L['label']}: debt paid off, {L['balance']:,.0f} CHF")
                        L["balance"] = 0.0

        # prestiti con rata e beni posseduti (spostamenti: non cambiano il patrimonio, salvo interessi e valore)
        side = -transfers.get("debt_repay", 0.0)
        # Pension savings taken out early (e.g. as home equity): the money moves to the account, and the
        # one-off tax on the capital paid out is a real cost.
        for (pt, pamt, plabel, pcur) in c.pension_withdrawals:
            take = min(pension, max(pamt * fx(pcur), 0.0)) if pt == t else 0.0
            if take > EPS:
                add(transfers, "from_pension", take)
                pension -= take
                side += take
                add(flows, "pension_withdrawal_tax", -take * a["pension_withdrawal_tax_rate"])
                events.append(f"{plabel}: {take:,.0f} CHF taken from pension savings, "
                              f"{take * a['pension_withdrawal_tax_rate']:,.0f} CHF withdrawal tax")
        mandatory_debt_service = credit_interest
        for L in c.loans:
            lfx = fx(L.get("currency", "CHF"))
            if not L.get("opening") and t == L["start"]:
                drawn = L["principal"] * lfx
                L["balance"] = drawn
                L["drawn_chf"] = drawn
                L["payment_chf"] = L["payment"] * lfx
                add(transfers, "loan_draw", drawn)
                side += drawn
                events.append(f"{L['label']}: loan of {drawn:,.0f} CHF")
            elif L["balance"] > EPS:
                floating = L.get("rate_basis") == "short_rate_plus"     # rate = margin above the short rate
                eff_rate = max(world.short_rate[t], 0.0) + L["rate"] if floating else L["rate"]
                interest = L["balance"] * eff_rate / 12
                add(flows, f"interest:{L['label']}", -interest)
                early = L.get("end") is not None and t >= L["end"]          # data di fine = estinzione anticipata
                amort = L.get("amortization", "annuity")
                if amort == "interest_only":
                    sched_part = 0.0
                elif amort == "linear":                                     # equal capital instalments
                    sched_part = min(L["balance"], (L.get("drawn_chf") or L["balance"]) / L.get("term", 12))
                else:
                    pay_chf = L.get("payment_chf", L["payment"])
                    if floating:                                            # instalment follows the rate
                        left, rm = max(L["start"] + L.get("term", 12) - t, 1), eff_rate / 12
                        pay_chf = L["balance"] / left if abs(rm) < 1e-12 else L["balance"] * rm / (1 - (1 + rm) ** -left)
                    sched_part = min(L["balance"], max(pay_chf - interest, 0.0))
                part = L["balance"] if early else sched_part
                if L["balance"] - part <= EPS:
                    part = L["balance"]
                add(transfers, "loan_repay", part)
                L["balance"] -= part
                side -= part
                mandatory_debt_service += interest + (sched_part if early else part)
                if L["balance"] <= EPS and part > EPS:
                    L["balance"] = 0.0
                    events.append(f"{L['label']}: loan paid off")
        for A in c.assets:
            afx = fx(A.get("currency", "CHF"))
            if t == A["start"]:
                bought = A["price"] * afx
                A["value"] = bought
                add(transfers, "buy_asset", bought)
                side -= bought
                events.append(f"{A['label']}: purchase for {bought:,.0f} CHF")
                if A.get("purchase_cost_rate"):
                    add(flows, f"one_off:{A['label']}: purchase costs", -bought * A["purchase_cost_rate"])
                check = _lending_check(A, bought, [L for L in c.loans if not L.get("opening") and L["start"] == t],
                                       flows, a, str(per))
                if check:
                    lending_checks.append(check)
            elif A["value"] > 0 and A["end"] is not None and t == A["end"]:
                add(transfers, "sell_asset", A["value"])
                side += A["value"]
                events.append(f"{A['label']}: sold for {A['value']:,.0f} CHF")
                A["value"] = 0.0
            elif A["value"] > 0:
                if A.get("upkeep_rate"):                      # upkeep follows the value of what is owned
                    upkeep = A["value"] * A["upkeep_rate"] / 12
                    add(flows, "expense:upkeep", -upkeep)
                    exp_total += upkeep
                ret = A["value"] * ((1 + A["rate"]) ** (1 / 12) - 1)
                add(non_cash, "asset_value_change", ret)
                A["value"] += ret

        cash += sum(flows.values()) + side
        if to_pension:
            transfers["to_pension"] = to_pension
            cash -= to_pension
            pension += to_pension

        # 3. rendimenti (non passano dalla cassa)
        add(non_cash, "investment_return", inv * world.equity_return[t])
        inv += inv * world.equity_return[t]
        pen_ret = (pension - to_pension) * ((1 + a["pension_return_annual"]) ** (1 / 12) - 1)
        add(non_cash, "pension_return", pen_ret)
        pension += pen_ret + non_cash.get("pension_employer", 0.0)

        # 4-5. cascata di liquidita e rimborso
        buffer = a["cash_buffer_months"] * exp_total
        shortfall = 0.0
        if cash < 0:
            sell = min(inv, -cash)
            if sell > EPS:
                transfers["sell_investments"] = sell
                inv -= sell
                cash += sell
                events.append(f"Sold investments for {sell:,.0f} CHF")
            if cash < -EPS:
                draw = min(max(cap - credit, 0.0), -cash)
                if draw > EPS:
                    transfers["credit_draw"] = draw
                    credit += draw
                    cash += draw
            if cash < -EPS:
                shortfall = -cash
                if unsustainable_from is None:
                    unsustainable_from = str(per)
                    events.append("Credit cap reached: plan is financially unsustainable")
        else:
            for (s, en, amt, cond, icur) in c.investments:
                if _active(s, en, t) and cond_ok(cond):
                    amt_chf = amt * fx(icur)
                    if credit <= EPS and cash - amt_chf >= buffer:
                        transfers["to_investments"] = transfers.get("to_investments", 0.0) + amt_chf
                        cash -= amt_chf
                        inv += amt_chf
                    else:
                        events.append("Investment transfer skipped: insufficient liquidity")
            if credit > EPS and cash > buffer:
                repay = min(credit, cash - buffer)
                transfers["credit_repay"] = repay
                credit -= repay
                cash -= repay
                if credit <= EPS:
                    credit = 0.0
                    events.append("Credit facility fully repaid")

        # 6. controlli
        loans_now = sum(L["balance"] for L in c.loans)
        assets_now = sum(A["value"] for A in c.assets)
        debt = credit + loans_now
        nw = cash + inv + pension + assets_now - debt
        nw_real = nw / P if P > 0 else nw
        tr = (-transfers.get("to_pension", 0) + transfers.get("from_pension", 0) - transfers.get("to_investments", 0)
              + transfers.get("sell_investments", 0) + transfers.get("credit_draw", 0)
              - transfers.get("credit_repay", 0) + transfers.get("loan_draw", 0)
              - transfers.get("loan_repay", 0) - transfers.get("buy_asset", 0) + transfers.get("sell_asset", 0)
              - transfers.get("debt_repay", 0))
        checks = {
            "cash_identity": abs(cash0 + sum(flows.values()) + tr - cash) < 1e-6,
            "net_worth_identity": abs(nw0 + sum(flows.values()) + sum(non_cash.values()) - nw) < 1e-6,
            "non_negative": inv >= -EPS and pension >= -EPS and credit >= -EPS and loans_now >= -EPS and credit <= cap + EPS,
            "finite": all(math.isfinite(v) for v in (cash, inv, pension, credit, loans_now, nw, nw_real)),
            "shortfall_only_at_cap": shortfall == 0 or credit >= cap - EPS,
        }
        n_checks += len(checks)
        failed += [f"{per}:{k}" for k, ok in checks.items() if not ok]

        income_net = sum(v for k, v in flows.items() if k.startswith(("income:", "gross:", "benefit:"))) \
            + flows.get("social_contributions", 0) + flows.get("deductions_abroad", 0) \
            + flows.get("income_tax", 0) - to_pension
        earned_real.append((income_net - other_income) / P if P > 0 else 0.0)
        if mandatory_debt_service <= EPS:
            dsr: Optional[float] = 0.0
            dsr_breach = False
        elif income_net <= EPS:
            dsr = None
            dsr_breach = True
        else:
            dsr = round(mandatory_debt_service / income_net, 4)
            dsr_breach = dsr > max_dsr
        totals["interest"] -= sum(v for k, v in flows.items() if k.startswith("interest:"))
        totals["tax"] -= flows.get("income_tax", 0) + flows.get("social_contributions", 0) + flows.get("deductions_abroad", 0)
        totals["months_in_credit"] += credit > EPS
        totals["months_dsr_breach"] += int(dsr_breach)
        r2 = lambda d: {k: round(v, 2) for k, v in d.items()}  # noqa: E731
        months.append(MonthLedger(
            t=t, month=str(per), age=age, cash=round(cash, 2), investments=round(inv, 2),
            pension=round(pension, 2), debt=round(debt, 2), assets=round(assets_now, 2),
            loans=round(loans_now, 2), net_worth=round(nw, 2),
            price_index=round(P, 6), net_worth_real=round(nw_real, 2),
            income_net=round(income_net, 2), expenses=round(exp_total, 2), flows=r2(flows),
            transfers=r2(transfers), non_cash=r2(non_cash), events=events,
            in_credit=credit > EPS, shortfall=round(shortfall, 2),
            debt_service_ratio=dsr, dsr_breach=dsr_breach,
        ))

    last = months[-1]
    liquid = [m.cash + m.investments - (m.debt - m.loans) for m in months]
    # Debt-free = the first month from which no debt of any kind (overdraft, loans, mortgage) remains until the end.
    # None when some debt is still open at the end of the horizon; 0 when there is never any debt.
    last_debt = max((m.t for m in months if m.debt > EPS), default=-1)
    debt_free = None if last_debt == months[-1].t else last_debt + 1
    goal_status = []
    for g in [*state.goals, *plan.goals]:
        gp = pd.Period(g.target_date[:7], "M")
        idx = (gp - start).n
        low = g.target_chf if g.target_low_chf is None else g.target_low_chf
        high = g.target_chf if g.target_high_chf is None else g.target_high_chf

        def first_month(target):
            t = next((m.t for m, lw in zip(months, liquid) if lw >= target), None)
            return None if t is None else months[t].month
        goal_status.append({
            "goal_id": g.goal_id, "name": g.name, "target_chf": g.target_chf, "target_month": str(gp),
            "provenance": g.provenance,
            "liquid_wealth_at_target": round(liquid[idx], 2) if 0 <= idx < horizon else None,
            "reached_in_time": bool(0 <= idx < horizon and liquid[idx] >= g.target_chf),
            "first_reached_month": first_month(g.target_chf),
            # With an uncertain cost: when each of five evenly spaced costs, modest to comfortable, becomes affordable.
            "first_reached_steps": [first_month(low + (high - low) * k / 4) for k in range(5)],
        })
    dsrs = [m.debt_service_ratio for m in months if m.debt_service_ratio is not None]
    kpis = {
        "closing_cash": last.cash,
        "closing_cash_real": round(last.cash / last.price_index, 2) if last.price_index > 0 else last.cash,
        "closing_net_worth": last.net_worth,
        "closing_net_worth_real": last.net_worth_real,
        "closing_liquid_wealth": round(liquid[-1], 2), "min_liquid_wealth": round(min(liquid), 2),
        "max_debt": max(m.debt for m in months),
        "max_shortfall": max(m.shortfall for m in months),
        "total_interest_paid": round(totals["interest"], 2),
        "total_taxes_and_contributions": round(totals["tax"], 2),
        "months_in_credit": float(totals["months_in_credit"]),
        "months_dsr_breach": float(totals["months_dsr_breach"]),
        "max_dsr": round(max(dsrs), 4) if dsrs else None,
        "debt_free_month_index": None if debt_free is None else float(debt_free),
        "first_shortfall_month_index": next((float(m.t) for m in months if m.shortfall > 0), None),
        "months_unemployed": float(months_unemployed), "months_searching": float(months_searching),
        "freedom_months_end": round(liquid[-1] / last.expenses, 1) if last.expenses > 0 else None,
    }
    return Trajectory(
        profile_id=state.identity.profile_id, plan_id=plan.id, plan_name=plan.name, world_id=world.id,
        start_month=str(start), horizon=horizon, assumptions_used={**{k: a[k] for k in (
            "inflation_annual", "wage_growth_real_macro", "short_rate_annual", "loan_spread_annual",
            "credit_cap_chf", "cash_buffer_months", "stress_discretionary_cut", "social_contribution_rate",
            "legal_max_credit_rate", "tax_rate_scale", "master_premium_drawn", "retirement_age_used")}, **c.used,
            **({"salary_luck_factor": round(salary_factor, 4)} if dice is not None else {})},
        opening={k: round(v, 2) for k, v in opening.items()}, months=months, kpis=kpis,
        sustainable=unsustainable_from is None, unsustainable_from=unsustainable_from,
        goal_status=goal_status, lending_checks=lending_checks,
        checks={"n_checks": n_checks, "n_failed": len(failed), "failed": failed[:20]},
    )
