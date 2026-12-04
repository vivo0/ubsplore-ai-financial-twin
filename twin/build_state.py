"""Costruisce lo stato del gemello (TwinState) di un profilo a partire dai dati.

Regole dichiarate:
- Ritmo di base = media degli ultimi 12 mesi osservati (mesi senza movimenti contano zero).
- Voci a data fissa (istruzione, bonus): mesi dell'anno osservati e importo medio per pagamento.
- Viaggi: poche volte l'anno, quindi ritmo calcolato su tutti i mesi osservati.
- Spese impreviste: fuori dal ritmo di base; se ne ricava frequenza e importi per la persona.
- Liquidita: ultimo saldo osservato. Investimenti e debiti: fotografia iniziale riportata senza
  variazioni (ipotesi, perche i dati non ne contengono i movimenti).
"""
from __future__ import annotations

from functools import lru_cache

import pandas as pd

from contracts.models import (
    Buckets, Debt, Diagnostics, FlowLine, Goal, Identity, MonthRow, OpeningAdjustment,
    SuggestedFork, TwinState, UnexpectedCalibration, Valued,
)
from . import config as C
from .ingest import load_events, load_monthly
from .reconcile import reconcile_all
from .sources import cash_balances, profiles, table


@lru_cache(maxsize=1)
def _recon() -> pd.DataFrame:
    return reconcile_all().set_index("profile_id")


@lru_cache(maxsize=1)
def _monthly_by_profile():
    return dict(tuple(load_monthly().groupby("profile_id")))


@lru_cache(maxsize=1)
def _events_by_profile():
    return dict(tuple(load_events().groupby("profile_id")))


@lru_cache(maxsize=8)
def _population_unexpected(until: str | None = None) -> dict:
    """Imprevisti su tutti i profili, e quanto del dato personale e' segnale (empirical Bayes, metodo dei momenti).

    Frequenza: se i conteggi per persona variano quanto un puro caso (varianza = media) il dato personale non
    porta informazione e il peso va a zero. Importo: stessa logica, varianza tra persone al netto del rumore.
    """
    ev = load_events()
    ev = ev[ev["category"].isin(C.EXPENSE_UNEXPECTED)]
    cb = cash_balances()
    if until is not None:
        ev, cb = ev[ev["month"] <= until], cb[cb["month"] <= until]
    months = cb.groupby("profile_id").size()
    counts = ev.groupby("profile_id").size().reindex(months.index).fillna(0.0)
    amt = ev["amount_chf"].abs()
    if amt.empty or months.sum() == 0:
        return {"n": int(len(months)), "rate": 0.0, "mean": 0.0, "tau2": 0.0, "between": 0.0, "within": 1.0, "quantiles": []}
    rate = float(counts.sum() / months.sum())
    n_bar = float(months.mean())
    tau2 = max(0.0, float(counts.var() - counts.mean())) / n_bar ** 2          # varianza vera della frequenza mensile
    g = amt.groupby(ev["profile_id"])
    multi = g.filter(lambda s: len(s) >= 2).groupby(ev["profile_id"])
    within = float(multi.var().mean()) if multi.ngroups else float(amt.var())
    between = max(0.0, float(multi.mean().var() - within / multi.size().mean())) if multi.ngroups > 1 else 0.0
    q = [float(x) for x in amt.quantile([i / 50 + 0.01 for i in range(50)])]
    return {"n": int(len(months)), "rate": rate, "mean": float(amt.mean()), "tau2": tau2,
            "between": between, "within": within, "quantiles": q}


def _r(x: float) -> float:
    return round(float(x), 2)


def build_state(profile_id: str, include_history: bool = True, until: str | None = None) -> TwinState:
    """until="2025-12": costruisce il gemello come se i dati finissero in quel mese (per le verifiche sul passato)."""
    prof = profiles().set_index("profile_id")
    if profile_id not in prof.index:
        raise KeyError(f"Profilo sconosciuto: {profile_id}")
    p = prof.loc[profile_id]

    cb = cash_balances()
    cb = cb[cb["profile_id"] == profile_id].sort_values("month")
    if until is not None:
        cb = cb[cb["month"] <= until]
    months = cb["month"].tolist()
    n = len(months)
    last12 = months[-C.BASELINE_MONTHS:]
    first12 = months[:C.BASELINE_MONTHS]
    as_of = (pd.Period(months[-1], "M").end_time).strftime("%Y-%m-%d")

    tx = _monthly_by_profile().get(profile_id, pd.DataFrame(columns=["month", "category", "amount_chf"]))
    piv = (
        tx.pivot_table(index="month", columns="category", values="amount_chf", aggfunc="sum")
        .reindex(months).fillna(0.0)
    )
    ev = _events_by_profile().get(profile_id, pd.DataFrame(columns=["date", "month", "category", "amount_chf"]))
    if until is not None:
        ev = ev[ev["month"] <= until]

    def col(cat: str) -> pd.Series:
        return piv[cat] if cat in piv.columns else pd.Series(0.0, index=months)

    win12 = f"{last12[0]}..{last12[-1]}"
    win_all = f"{months[0]}..{months[-1]}"

    def recurring(cat: str, direction: str, kind: str) -> FlowLine | None:
        s = col(cat).loc[last12].abs()
        if s.sum() == 0:
            return None
        return FlowLine(
            category=cat, direction=direction, kind=kind,
            essential=(cat in C.ESSENTIAL) if direction == "expense" else None,
            monthly_chf=_r(s.mean()), monthly_sd_chf=_r(s.std(ddof=1)) if len(s) > 1 else 0.0,
            window=win12, rule="media degli ultimi 12 mesi osservati",
        )

    def scheduled(cat: str, direction: str) -> FlowLine | None:
        e = ev[ev["category"] == cat]
        if e.empty:
            return None
        per_year = len(e) / (n / 12)
        amount = e["amount_chf"].abs().mean()
        cal = sorted({int(d[5:7]) for d in e["date"]})
        return FlowLine(
            category=cat, direction=direction, kind="scheduled",
            essential=(cat in C.ESSENTIAL) if direction == "expense" else None,
            monthly_chf=_r(amount * per_year / 12), schedule_months=cal,
            amount_per_occurrence_chf=_r(amount), occurrences_per_year=round(per_year, 2),
            window=win_all, rule="mesi dell'anno osservati e importo medio per pagamento",
        )

    def irregular(cat: str) -> FlowLine | None:
        e = ev[ev["category"] == cat]
        if e.empty:
            return None
        per_year = len(e) / (n / 12)
        amount = e["amount_chf"].abs().mean()
        return FlowLine(
            category=cat, direction="expense", kind="irregular", essential=False,
            monthly_chf=_r(amount * per_year / 12), amount_per_occurrence_chf=_r(amount),
            occurrences_per_year=round(per_year, 2), window=win_all,
            rule="poche volte l'anno: ritmo calcolato su tutti i mesi osservati",
        )

    income = [x for x in (
        [recurring(c, "income", "variable") for c in C.INCOME_RECURRING]
        + [scheduled(c, "income") for c in C.INCOME_SCHEDULED]) if x]
    expenses = [x for x in (
        [recurring(c, "expense", "fixed") for c in C.EXPENSE_FIXED]
        + [recurring(c, "expense", "variable") for c in C.EXPENSE_VARIABLE_ESSENTIAL + C.EXPENSE_VARIABLE_DISCRETIONARY]
        + [scheduled(c, "expense") for c in C.EXPENSE_SCHEDULED]
        + [irregular(c) for c in C.EXPENSE_IRREGULAR]) if x]

    ue = ev[ev["category"].isin(C.EXPENSE_UNEXPECTED)]["amount_chf"].abs().tolist()
    pop = _population_unexpected(until)
    obs_p, obs_mean = len(ue) / n, (sum(ue) / len(ue) if ue else 0.0)
    w_f = n * pop["tau2"] / (n * pop["tau2"] + pop["rate"]) if pop["rate"] > 0 else 1.0
    w_s = len(ue) * pop["between"] / (len(ue) * pop["between"] + pop["within"]) if ue and pop["mean"] > 0 else 0.0
    if pop["mean"] <= 0:
        w_s = 1.0
    use_p = w_f * obs_p + (1 - w_f) * pop["rate"]
    use_mean = w_s * obs_mean + (1 - w_s) * pop["mean"]
    scale = use_mean / pop["mean"] if pop["mean"] > 0 else 1.0
    amounts = [_r(a * scale) for a in pop["quantiles"]] or [_r(a) for a in ue]   # forma: tutta la popolazione
    unexpected = UnexpectedCalibration(
        n_events=len(ue), months_observed=n, monthly_probability=round(use_p, 4),
        mean_chf=_r(sum(amounts) / len(amounts)) if amounts else 0.0,
        min_chf=_r(min(amounts)) if amounts else 0.0, max_chf=_r(max(amounts)) if amounts else 0.0,
        amounts_chf=amounts,
        observed_probability=round(obs_p, 4), observed_mean_chf=_r(obs_mean),
        population_probability=round(pop["rate"], 4), population_mean_chf=_r(pop["mean"]),
        personal_weight_frequency=round(w_f, 3), personal_weight_size=round(w_s, 3), population_profiles=pop["n"],
    )

    # --- contenitori ---------------------------------------------------------
    cash_now = float(cb["closing_cash_chf"].iloc[-1])
    assets = table("synthetic-assets")
    inv = assets[(assets["profile_id"] == profile_id) & (assets["asset_type"] == "investment_portfolio")]
    inv_value = float(inv["value_chf"].sum())
    inv_date = inv["as_of_date"].iloc[0] if len(inv) else "n/d"
    liab = table("synthetic-liabilities")
    liab = liab[liab["profile_id"] == profile_id]
    debts = [
        Debt(
            liability_id=r.liability_id, liability_type=r.liability_type,
            principal_chf=_r(r.opening_principal_chf),
            annual_interest_rate=None if pd.isna(r.annual_interest_rate) else float(r.annual_interest_rate),
            monthly_payment_chf=_r(r.monthly_payment_chf), as_of=r.as_of_date, provenance="observed",
            note="Fotografia iniziale; nei dati il debito non e ammortizzato. Riportato senza variazioni (ipotesi).",
        ) for r in liab.itertuples()
    ]
    buckets = Buckets(
        cash=Valued(value=_r(cash_now), provenance="observed",
                    source=f"synthetic-cash-balances.csv, chiusura {months[-1]}"),
        investments=Valued(
            value=_r(inv_value), provenance="assumption" if inv_value else "observed",
            source="synthetic-assets.csv",
            note=(f"Valore al {inv_date}, riportato senza variazioni: i dati non contengono movimenti."
                  if inv_value else "Nessun portafoglio nei dati."),
        ),
        pension=Valued(value=0.0, provenance="assumption", source="non presente nei dati",
                       note="Previdenza non osservata: parte da zero per ipotesi."),
        debts=debts,
    )

    adjustments = []
    if cash_now < 0:
        adjustments.append(OpeningAdjustment(
            type="loan_to_cover_overdraft", lender="Illustrative credit facility (assumption)", principal_chf=_r(-cash_now),
            annual_rate_key="loan_spread_annual",
            note="Decision D6: observed negative closing cash is modeled as an explicit opening credit facility. "
                 "Illustrative rate from assumptions registry — not a real bank offer.",
        ))

    # --- obiettivi e bivi suggeriti -----------------------------------------
    g = table("synthetic-goals")
    goals = [Goal(goal_id=r.goal_id, name=r.goal_name, target_chf=_r(r.target_amount_chf),
                  target_date=r.target_date, priority=r.priority)
             for r in g[g["profile_id"] == profile_id].itertuples()]
    le = table("life-events")
    forks = [SuggestedFork(event_id=r.event_id, event_type=r.event_type, event_date=r.event_date,
                           linked_scenario_id=None if pd.isna(r.linked_scenario_id) else r.linked_scenario_id,
                           status=r.status)
             for r in le[le["profile_id"] == profile_id].itertuples()]

    # --- storia e diagnostica ------------------------------------------------
    inc_cols = [c for c in piv.columns if c in C.INCOME_RECURRING + C.INCOME_SCHEDULED]
    exp_cols = [c for c in piv.columns if c not in inc_cols]
    inc_m = piv[inc_cols].sum(axis=1)
    exp_m = -piv[exp_cols].sum(axis=1)
    history = []
    if include_history:
        for r in cb.itertuples():
            history.append(MonthRow(
                month=r.month, opening_chf=_r(r.opening_cash_chf), income_chf=_r(inc_m[r.month]),
                expenses_chf=_r(exp_m[r.month]), net_chf=_r(inc_m[r.month] - exp_m[r.month]),
                closing_chf=_r(r.closing_cash_chf),
                by_category={c: _r(v) for c, v in piv.loc[r.month].items() if v != 0},
            ))

    neg = cb[cb["closing_cash_chf"] < 0]
    baseline_income = sum(x.monthly_chf for x in income)
    baseline_exp = sum(x.monthly_chf for x in expenses) + unexpected.monthly_probability * unexpected.mean_chf

    def drift(s: pd.Series) -> float | None:
        a, b = s.loc[first12].sum(), s.loc[last12].sum()
        return round(float(b / a - 1), 4) if n >= 24 and a > 0 else None

    rec = _recon().loc[profile_id]
    avg_inc, avg_exp = float(inc_m.mean()), float(exp_m.mean())
    diagnostics = Diagnostics(
        months_observed=n, avg_monthly_income_chf=_r(avg_inc), avg_monthly_expenses_chf=_r(avg_exp),
        avg_monthly_net_chf=_r(avg_inc - avg_exp), baseline_monthly_net_chf=_r(baseline_income - baseline_exp),
        first_negative_month=None if neg.empty else neg["month"].iloc[0], months_negative=int(len(neg)),
        savings_rate=round((avg_inc - avg_exp) / avg_inc, 4) if avg_inc > 0 else None,
        drift_expenses_last12_vs_first12=drift(exp_m), drift_income_last12_vs_first12=drift(inc_m),
        sustainable=bool(baseline_income - baseline_exp >= 0 and cash_now >= 0),
        reconciled=bool(rec["reconciled"]), reconciliation_max_abs_diff_chf=round(float(rec["max_abs_diff"]), 4),
    )

    years = (pd.Timestamp(as_of) - pd.Timestamp(p["as_of_date"])).days / 365.25
    identity = Identity(
        profile_id=profile_id, display_name=p["display_name"], age=int(p["age_at_start"] + round(years)),
        age_at_data_start=int(p["age_at_start"]), city=p["city"], canton=p["canton"], country=p["country"],
        currency=p["currency"], employment_status=p["employment_status"], household_type=p["household_type"],
        synthetic=bool(p["synthetic"]),
    )
    notes = [
        "Synthetic data used for UBS challenge — no real client or personal financial records.",
        "Baseline cash-flow rhythm describes recent synthetic history; it is not a forecast.",
        "Decision D4: salary_or_support is modeled as net regular income unless replaced by a new job action.",
    ]
    return TwinState(
        as_of=as_of, identity=identity, buckets=buckets, income=income, expenses=expenses,
        unexpected=unexpected, goals=goals, suggested_forks=forks, opening_adjustments=adjustments,
        history=history, diagnostics=diagnostics, notes=notes,
    )
