"""Simulated macro worlds (var-lab B0 when present, plus deterministic built-in stress fallback).

Every plan is simulated across the exact SAME macro worlds and personal-event dice (Common Random Numbers),
so differences reflect user choices rather than sampling noise.
"""
from __future__ import annotations

from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from typing import Optional

import numpy as np

from contracts.models import Plan, TwinState, World
from . import constraints as limits
from .registry import default_assumptions
from .simulate import Dice, simulate

FILE = Path(__file__).resolve().parent.parent / "data_cache" / "worlds_b0.npz"
_FALLBACK_WORLDS = 300


@lru_cache(maxsize=1)
def _raw():
    if not FILE.exists():
        return None
    return dict(np.load(FILE, allow_pickle=False))


def world_source() -> str:
    return "var_lab_b0" if _raw() is not None else "built_in_stress_ensemble"


def n_worlds() -> int:
    r = _raw()
    return int(r["price_index"].shape[0]) if r is not None else _FALLBACK_WORLDS


def _synthetic_world(i: int, horizon: int) -> World:
    """Deterministic seeded stress-world fallback when data_cache/worlds_b0.npz is not prebuilt."""
    a = default_assumptions()
    rng = np.random.default_rng([202604, i])
    # Mean-reverting monthly inflation, short rate, equity, FX, and unemployment paths
    pi_ann = float(np.clip(rng.normal(a["inflation_annual"], 0.012), -0.005, 0.055))
    g_ann = float(np.clip(rng.normal(a["wage_growth_real_macro"], 0.004), -0.005, 0.02))
    sr = float(np.clip(rng.normal(a["short_rate_annual"], 0.008), -0.005, 0.035))
    eq_mean = (1.0 + a["equity_return_annual"]) ** (1.0 / 12.0) - 1.0
    eq_ret = np.clip(rng.normal(eq_mean, 0.042, size=horizon), -0.35, 0.35)
    eur_drift = np.cumsum(rng.normal(0.0, 0.006, size=horizon))
    usd_drift = np.cumsum(rng.normal(0.0, 0.009, size=horizon))
    gbp_drift = np.cumsum(rng.normal(0.0, 0.008, size=horizon))
    unemp = np.clip(a["unemployment_ref"] + np.cumsum(rng.normal(0.0, 0.0012, size=horizon)), 0.015, 0.075)
    return World(
        id=f"b0-{i:04d}", label=f"Stress world {i}", horizon=horizon,
        price_index=[(1.0 + pi_ann) ** (t / 12.0) for t in range(horizon)],
        wage_index=[((1.0 + pi_ann) * (1.0 + g_ann)) ** (t / 12.0) for t in range(horizon)],
        short_rate=[sr] * horizon,
        equity_return=eq_ret.tolist(),
        fx={
            "EUR": np.clip(a["fx_eur_chf"] * np.exp(eur_drift), 0.75, 1.15).tolist(),
            "USD": np.clip(a.get("fx_usd_chf", 0.88) * np.exp(usd_drift), 0.65, 1.15).tolist(),
            "GBP": np.clip(a.get("fx_gbp_chf", 1.12) * np.exp(gbp_drift), 0.85, 1.40).tolist(),
        },
        unemployment=unemp.tolist(),
    )


def load_world(i: int, horizon: int = 120) -> World:
    r = _raw()
    if r is None:
        return _synthetic_world(i, horizon)
    a = default_assumptions()
    g = lambda k: r[k][i, :horizon].tolist()  # noqa: E731
    return World(
        id=f"b0-{i:04d}", label=f"Simulated world {i}", horizon=horizon,
        price_index=g("price_index"), wage_index=g("wage_index"), short_rate=g("short_rate"),
        equity_return=g("equity_return"),
        fx={
            "EUR": g("eurchf"),
            "USD": [a.get("fx_usd_chf", 0.88)] * horizon,
            "GBP": [a.get("fx_gbp_chf", 1.12)] * horizon,
        },
        unemployment=g("unemployment"),
    )


def _record_months(samples, world_index, months):
    # Missing flows (e.g. months without a job or shock) contribute zero in that world.
    for t, m in enumerate(months):
        values = {
            "net_worth": m.net_worth, "cash": m.cash, "debt": m.debt,
            "assets_savings": m.assets + m.investments + m.pension,
            "income_net": m.income_net, "expenses": m.expenses,
            "balance": m.income_net - m.expenses, "shortfall": m.shortfall,
            **{k: v for k, v in m.flows.items() if k != "pension_withdrawal_tax"},
        }
        if "to_pension" in m.transfers:
            values["to_pension"] = -m.transfers["to_pension"]
        # Buying or selling an asset moves cash into or out of "assets": it is not an expense, so without these
        # rows a 250'000 purchase would be invisible next to its running costs.
        if "buy_asset" in m.transfers:
            values["one_off:Purchase paid from cash"] = -m.transfers["buy_asset"]
        if "sell_asset" in m.transfers:
            values["one_off:Sale proceeds"] = m.transfers["sell_asset"]
        # A loan is the same kind of movement: the money arrives, then the capital goes back month by month.
        # Only the interest is a cost, so without these rows the instalment would show as interest alone.
        if "from_pension" in m.transfers:
            values["one_off:Pension savings withdrawn"] = m.transfers["from_pension"]
        if "pension_withdrawal_tax" in m.flows:
            values["one_off:Tax on pension withdrawal"] = m.flows["pension_withdrawal_tax"]
        if "loan_draw" in m.transfers:
            values["one_off:Loan paid out"] = m.transfers["loan_draw"]
        repaid = m.transfers.get("loan_repay", 0.0) + m.transfers.get("debt_repay", 0.0)
        if repaid:
            values["one_off:Loan repayment (capital)"] = -repaid
        for key, amount in values.items():
            samples[key][world_index, t] = -amount if key.startswith("expense:") else amount


def _monthly_ranges(samples):
    bands = {}
    for key, values in samples.items():
        q = np.percentile(values, [5, 25, 75, 95], axis=0).round(2)
        bands[key] = dict(zip(("p5", "p25", "p75", "p95"), q.tolist()))
        bands[key]["active"] = values.any(axis=0).tolist()
    return bands


def run_many(state: TwinState, plans: list[Plan], n: int = 500, horizon: int = 120,
             assumptions: Optional[dict[str, float]] = None, personal_events: bool = True,
             seed: int = 0, monthly_ranges: bool = False) -> dict:
    """Simulate every plan across the same n macro worlds and summarize both real and nominal outcomes."""
    n = min(n, n_worlds())
    nw = {p.id: np.zeros((n, horizon)) for p in plans}
    nw_real = {p.id: np.zeros((n, horizon)) for p in plans}
    samples = {p.id: defaultdict(lambda: np.zeros((n, horizon))) for p in plans} if monthly_ranges else {}
    unsust = {p.id: np.zeros(n, bool) for p in plans}
    unemp = {p.id: np.zeros(n) for p in plans}
    maxdebt = {p.id: np.zeros(n) for p in plans}
    plan_goals = {p.id: [*state.goals, *p.goals] for p in plans}
    goals = {p.id: np.zeros((n, len(plan_goals[p.id])), bool) for p in plans}
    # reached_by[world, goal, month]: the goal has been reached at or before that month, while still solvent.
    # The five layers are evenly spaced costs of the goal, from its modest to its comfortable version.
    reached_by = {p.id: np.zeros((n, len(plan_goals[p.id]), 5, horizon), bool) for p in plans}
    checked = {p.id: [] for p in plans}          # per world, how each of the plan's own limits fared
    failed = 0
    prem = []
    for i in range(n):
        w = load_world(i, horizon)
        for p in plans:
            dice = Dice.roll(seed, i, horizon) if personal_events else None   # Common Random Numbers across plans
            tr = simulate(state, p, world=w, assumptions=assumptions, horizon=horizon, dice=dice)
            nw[p.id][i] = [m.net_worth for m in tr.months]
            nw_real[p.id][i] = [m.net_worth_real for m in tr.months]
            if monthly_ranges:
                _record_months(samples[p.id], i, tr.months)
            if p is plans[0]:
                prem.append(tr.assumptions_used["master_premium_drawn"])
            unemp[p.id][i] = tr.kpis["months_unemployed"] + tr.kpis["months_searching"]
            maxdebt[p.id][i] = tr.kpis["max_debt"]
            for gi, g in enumerate(tr.goal_status):
                goals[p.id][i, gi] = bool(g["reached_in_time"] and tr.sustainable)
                start = tr.months[0].month
                for layer, first in enumerate(g["first_reached_steps"]):
                    if first and (tr.sustainable or first < tr.unsustainable_from):
                        t = (int(first[:4]) - int(start[:4])) * 12 + int(first[5:7]) - int(start[5:7])
                        reached_by[p.id][i, gi, layer, t:] = True
            unsust[p.id][i] = not tr.sustainable
            if p.constraints:
                checked[p.id].append(limits.evaluate(tr, p.constraints))
            failed += tr.checks["n_failed"]
    out = {
        "n_worlds": n, "horizon": horizon, "checks_failed": failed,
        "world_source": world_source(), "seed": seed,
        "provenance": "Synthetic data used for UBS challenge",
        "caveat": (
            f"Conditional simulated shares across {n} model worlds ({world_source()}, seed={seed}). "
            "These are stress-test frequencies under assumed distributions, not real-world forecast probabilities."
        ),
        "plans": {},
    }
    for p in plans:
        q = np.percentile(nw[p.id], [5, 25, 50, 75, 95], axis=0)
        qr = np.percentile(nw_real[p.id], [5, 25, 50, 75, 95], axis=0)
        out["plans"][p.id] = {
            "name": p.name,
            "final_p5": float(q[0, -1]), "final_p50": float(q[2, -1]), "final_p95": float(q[4, -1]),
            "final_real_p5": float(qr[0, -1]), "final_real_p50": float(qr[2, -1]), "final_real_p95": float(qr[4, -1]),
            "prob_unsustainable": float(unsust[p.id].mean()),
            "mean_months_without_job": float(unemp[p.id].mean()),
            "max_debt_p95": float(np.percentile(maxdebt[p.id], 95)),
            "prob_goal": {g.name: float(goals[p.id][:, gi].mean()) for gi, g in enumerate(plan_goals[p.id])},
            # One number per month: the share reached so far, averaged over futures and over the goal's cost range.
            "prob_goal_by_month": {g.name: np.round(reached_by[p.id][:, gi].mean(axis=(0, 1)), 3).tolist()
                                   for gi, g in enumerate(plan_goals[p.id])},
            "fan": {k: np.round(q[j], 0).tolist() for j, k in enumerate(["p5", "p25", "p50", "p75", "p95"])},
            "fan_real": {k: np.round(qr[j], 0).tolist() for j, k in enumerate(["p5", "p25", "p50", "p75", "p95"])},
        }
        if p.constraints:
            out["plans"][p.id]["constraints"] = limits.summarize_many(checked[p.id])["items"]
        if monthly_ranges:
            out["plans"][p.id]["monthly_ranges"] = _monthly_ranges(samples.pop(p.id))
    ids = [p.id for p in plans]
    # Compare worlds on real purchasing power, excluding unsustainable plans whenever a sustainable option exists
    final_real = np.column_stack([nw_real[i][:, -1] for i in ids])
    unsust_mat = np.column_stack([unsust[i] for i in ids])
    has_sust = (~unsust_mat).any(axis=1)
    ranked = np.where(unsust_mat & has_sust[:, None], -np.inf, final_real)
    best = ranked.argmax(axis=1)
    out["prob_best"] = {i: float((best == k).mean()) for k, i in enumerate(ids)}
    out["master_premium_by_world"] = np.array(prem)
    out["final_by_world"] = {i: nw[i][:, -1] for i in ids}
    return out


def breakeven_master_premium(state: TwinState, horizon: int = 120, assumptions: Optional[dict] = None) -> Optional[float]:
    """Minimum master's salary premium where Master's and Start Working finish equal in closing net worth."""
    from contracts.models import PlannedDecision
    mk = lambda d: Plan(id=d, name=d, decisions=[PlannedDecision(decision_id=d)])  # noqa: E731

    def gap(x: float) -> float:
        a = {**(assumptions or {}), "master_premium": x}
        f = lambda d: simulate(state, mk(d), assumptions=a, horizon=horizon).kpis["closing_net_worth"]  # noqa: E731
        return f("master") - f("work_now")

    lo, hi = -0.05, 0.40
    if gap(lo) * gap(hi) > 0:
        return None
    for _ in range(30):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if gap(mid) < 0 else (lo, mid)
    return round((lo + hi) / 2, 4)
