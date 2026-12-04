"""Analisi sopra il motore: sensibilita, ricerca all'indietro, verifica sul passato, gemello che si aggiorna."""
from __future__ import annotations

from typing import Optional

import numpy as np

from contracts.models import Plan, PlannedDecision, TwinState
from twin.build_state import build_state
from twin.sources import cash_balances, profiles
from .registry import assumptions_registry
from .simulate import simulate

# senza inflazione, interessi ne accantonamenti: i dati osservati non li contengono
REPLAY = {"inflation_annual": 0.0, "wage_growth_real_macro": 0.0, "short_rate_annual": 0.0,
          "loan_spread_annual": 0.0, "credit_cap_chf": 1e12, "cash_buffer_months": 0.0}


def _cash_only(s: TwinState) -> TwinState:
    """Per i confronti con i saldi osservati: solo il conto. I dati non contengono movimenti di
    investimenti ne rate dei debiti, quindi li togliamo dal confronto."""
    s = s.model_copy(deep=True)
    s.buckets.investments.value = 0.0
    s.buckets.debts = []
    return s


def _end_cash(tr) -> float:
    m = tr.months[-1]
    return m.cash - m.debt


def _plan(decision_ids: list[str], name: str = "") -> Plan:
    return Plan(id="+".join(decision_ids) or "baseline", name=name or "+".join(decision_ids) or "Continua come oggi",
                decisions=[PlannedDecision(decision_id=d) for d in decision_ids])


def sensitivity(state: TwinState, plan: Plan, compare_to: Optional[Plan] = None, horizon: int = 120,
                metric: str = "closing_net_worth", top: int = 12,
                base_assumptions: Optional[dict[str, float]] = None) -> dict:
    """Which assumptions move the outcome most (one-at-a-time min/max sweep)."""
    base_a = dict(base_assumptions or {})

    def value(ov: dict) -> float:
        a = {**base_a, **ov}
        v = simulate(state, plan, assumptions=a, horizon=horizon).kpis[metric]
        if compare_to is not None:
            v -= simulate(state, compare_to, assumptions=a, horizon=horizon).kpis[metric]
        return float(v)

    base = value({})
    rows = []
    for k, a in assumptions_registry().items():
        if a.min is None or a.max is None or a.min == a.max or k.endswith("_sd") or k == "salary_sigma":
            continue
        lo, hi = value({k: a.min}), value({k: a.max})
        if abs(lo - base) < 0.5 and abs(hi - base) < 0.5:
            continue
        rows.append({"key": k, "note": a.note or a.source, "unit": a.unit, "source_type": a.source_type,
                     "value": base_a.get(k, a.value), "min": a.min, "max": a.max, "at_min": round(lo), "at_max": round(hi),
                     "swing": round(abs(hi - lo)), "flips_sign": (lo > 0) != (hi > 0)})
    rows.sort(key=lambda r: -r["swing"])
    return {"metric": metric, "plan": plan.name, "compare_to": compare_to.name if compare_to else None,
            "base": round(base), "items": rows[:top]}


def solve(state: TwinState, plan: Plan, key: str, goal_name: Optional[str] = None, target: Optional[float] = None,
          month_index: Optional[int] = None, horizon: int = 120, assumptions: Optional[dict] = None) -> dict:
    """Backward goal-seeking: find the exact assumption value needed to reach a target."""
    a = assumptions_registry()[key]
    if a.min is None or a.max is None:
        raise KeyError(f"Assumption {key} has no bounds")

    def gap(x: float) -> float:
        tr = simulate(state, plan, assumptions={**(assumptions or {}), key: x}, horizon=horizon)
        if goal_name is not None:
            g = next(g for g in tr.goal_status if g["name"] == goal_name)
            if g["liquid_wealth_at_target"] is None:
                raise KeyError("Goal target date is beyond simulation horizon")
            return g["liquid_wealth_at_target"] - g["target_chf"]
        m = tr.months[month_index if month_index is not None else horizon - 1]
        return (m.cash + m.investments - (m.debt - m.loans)) - float(target)

    lo, hi = a.min, a.max
    glo, ghi = gap(lo), gap(hi)
    out = {"key": key, "unit": a.unit, "current": a.value, "min": a.min, "max": a.max, "gap_at_min": round(glo), "gap_at_max": round(ghi)}
    if glo >= 0 and ghi >= 0:
        return {**out, "status": "always_reached", "value": None}
    if glo < 0 and ghi < 0:
        return {**out, "status": "never_reached", "value": None}
    for _ in range(40):
        mid = (lo + hi) / 2
        if (gap(mid) >= 0) == (glo >= 0):
            lo = mid
        else:
            hi = mid
    v = hi if ghi >= 0 else lo
    return {**out, "status": "solved", "value": round(v, 4),
            "direction": "at least" if ghi >= 0 else "at most"}


def backtest(train_until: str = "2025-12", sample: Optional[int] = None) -> dict:
    """Verifica sul passato: il gemello costruito con i dati fino a `train_until` prevede i mesi successivi;
    confrontiamo il saldo previsto alla fine dei dati con quello osservato, per tutti i profili."""
    cb = cash_balances()
    last = cb["month"].max()
    actual = cb[cb["month"] == last].set_index("profile_id")["closing_cash_chf"]
    start = cb[cb["month"] == train_until].set_index("profile_id")["closing_cash_chf"]
    h = int(cb[cb["month"] > train_until]["month"].nunique())
    ids = profiles()["profile_id"].tolist()[:sample]
    pred, naive, spend = [], [], []
    for pid in ids:
        s = build_state(pid, include_history=False, until=train_until)
        tr = simulate(_cash_only(s), _plan([]), assumptions=REPLAY, horizon=h)
        pred.append(_end_cash(tr))
        naive.append(start[pid])                       # previsione ingenua: "il saldo non cambia"
        spend.append(s.diagnostics.avg_monthly_expenses_chf)
    ids_i = actual.loc[ids].to_numpy()
    err = np.array(pred) - ids_i
    err_naive = np.array(naive) - ids_i
    move = ids_i - start.loc[ids].to_numpy()
    rel = np.abs(err) / (np.array(spend) * h)
    return {
        "train_until": train_until, "months_predicted": h, "profiles": len(ids),
        "median_abs_error_chf": float(np.median(np.abs(err))), "p90_abs_error_chf": float(np.percentile(np.abs(err), 90)),
        "naive_median_abs_error_chf": float(np.median(np.abs(err_naive))),
        "median_error_as_share_of_spending": float(np.median(rel)),
        "bias_chf": float(np.mean(err)),
        "direction_correct": float(np.mean(np.sign(np.array(pred) - start.loc[ids].to_numpy()) == np.sign(move))),
        "r2": float(1 - np.sum(err ** 2) / np.sum((ids_i - ids_i.mean()) ** 2)),
    }


def replay(profile_id: str, first: int = 6) -> dict:
    """Gemello che si aggiorna: un mese alla volta, ricalcola dove finira il saldo a fine dati e
    segnala quanto il mese appena osservato si e allontanato dal ritmo previsto."""
    cb = cash_balances()
    cb = cb[cb["profile_id"] == profile_id].sort_values("month")
    months = cb["month"].tolist()
    closing = dict(zip(cb["month"], cb["closing_cash_chf"]))
    net = dict(zip(cb["month"], cb["net_transactions_chf"]))
    steps = []
    for k in range(first, len(months)):
        s = build_state(profile_id, include_history=False, until=months[k - 1])
        h = len(months) - k
        tr = simulate(_cash_only(s), _plan([]), assumptions=REPLAY, horizon=h)
        expected_net = tr.months[0].income_net - tr.months[0].expenses
        steps.append({
            "known_until": months[k - 1], "projected_end_balance": round(_end_cash(tr), 2),
            "next_month": months[k], "expected_net": round(expected_net, 2), "actual_net": round(net[months[k]], 2),
            "surprise": round(net[months[k]] - expected_net, 2),
        })
    return {"profile_id": profile_id, "end_month": months[-1], "actual_end_balance": closing[months[-1]], "steps": steps}
