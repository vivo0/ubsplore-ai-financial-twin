"""Constraints: evaluate a trajectory against user-defined or model/scenario limits.

Pure functions: they inspect a Trajectory and never alter the simulation. Every result is "calculated".

Supported constraint kinds (month by month, end-of-month nominal CHF or ratio):
  min_liquidity  floor   liquid wealth = cash + investments - flexible credit (kpis["min_liquid_wealth"]).
  max_dsr        ceiling MonthLedger.debt_service_ratio = mandatory debt service / net income.
                         A month with debt service and no net income is an undefined ratio -> breach.
  max_credit     ceiling flexible credit needed = (debt - loans) + shortfall.
  no_new_credit  ceiling cumulative new borrowing since simulation start (credit_draw + loan_draw).
                         Opening overdraft conversion is not counted as new borrowing. None -> 0 CHF.

Sign convention: margin >= 0 means met; margin < 0 means breached by |margin|.
  floors:   margin = worst_value - threshold  (worst_value = min over horizon)
  ceilings: margin = threshold - worst_value  (worst_value = max over horizon)
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Optional

import numpy as np

from contracts.models import Constraint, ConstraintResult, MonthLedger, Trajectory
from .registry import default_assumptions

_TOL = 1e-9
_FLOORS = {"min_liquidity"}
_UNITS = {"min_liquidity": "CHF", "max_dsr": "ratio", "max_credit": "CHF", "no_new_credit": "CHF"}


def liquid_wealth(m: MonthLedger) -> float:
    """Liquid wealth at month end (matches kpis['min_liquid_wealth'] in engine/simulate.py)."""
    return m.cash + m.investments - (m.debt - m.loans)


def _series(tr: Trajectory, kind: str) -> list[Optional[float]]:
    """Measured value per month; None = undefined (max_dsr with debt service and zero net income)."""
    if kind == "min_liquidity":
        return [liquid_wealth(m) for m in tr.months]
    if kind == "max_dsr":
        return [None if (m.debt_service_ratio is None and m.dsr_breach) else (m.debt_service_ratio or 0.0)
                for m in tr.months]
    if kind == "max_credit":
        return [(m.debt - m.loans) + m.shortfall for m in tr.months]
    if kind == "no_new_credit":
        out, total = [], 0.0
        for m in tr.months:
            total += m.transfers.get("credit_draw", 0.0) + m.transfers.get("loan_draw", 0.0)
            out.append(total)
        return out
    raise ValueError(f"Unknown constraint kind: {kind}")


def default_label(c: Constraint) -> str:
    """Neutral description of a constraint (model wording, no advice)."""
    th = 0.0 if c.threshold is None else c.threshold
    return {
        "min_liquidity": f"Liquid wealth stays at or above {th:,.0f} {c.currency} at every month end in the model",
        "max_dsr": f"Debt-service ratio stays at or below {th:.0%} of net income in the model",
        "max_credit": f"Flexible credit needed stays at or below {th:,.0f} {c.currency} in the model",
        "no_new_credit": ("No new borrowing in the model" if th == 0
                          else f"New borrowing stays at or below {th:,.0f} {c.currency} in the model"),
    }[c.kind]


def evaluate_one(tr: Trajectory, c: Constraint) -> ConstraintResult:
    floor = c.kind in _FLOORS
    th = 0.0 if c.threshold is None else c.threshold
    vals = _series(tr, c.kind)
    breach = [v is None or (v < th - _TOL if floor else v > th + _TOL) for v in vals]
    first = next((i for i, b in enumerate(breach) if b), None)
    defined = [v for v in vals if v is not None]
    if len(defined) < len(vals) or not defined:
        worst = margin = None
    else:
        worst = min(defined) if floor else max(defined)
        margin = worst - th if floor else th - worst
    nd = 4 if c.kind == "max_dsr" else 2
    return ConstraintResult(
        id=c.id, kind=c.kind, source=c.source, threshold=c.threshold, unit=_UNITS[c.kind],
        label=c.label or default_label(c), met=first is None,
        first_breach_month=None if first is None else tr.months[first].month,
        months_in_breach=sum(breach),
        worst_value=None if worst is None else round(worst, nd),
        margin=None if margin is None else round(margin, nd),
    )


def evaluate(tr: Trajectory, constraints: Sequence[Constraint]) -> list[ConstraintResult]:
    return [evaluate_one(tr, c) for c in constraints]


def scenario_constraints(tr: Trajectory, assumptions: Optional[Mapping[str, float]] = None) -> list[Constraint]:
    """Built-in model/scenario limits (credit cap and max DSR), labelled 'scenario' if overridden else 'default'."""
    ov = dict(assumptions or {})
    defaults = default_assumptions()
    cap_val = float(tr.assumptions_used.get("credit_cap_chf", defaults["credit_cap_chf"]))
    cap_eff = max(cap_val, float(tr.opening.get("credit", 0.0)))
    dsr_val = float(ov.get("max_dsr", defaults.get("max_dsr", 0.35)))
    return [
        Constraint(
            id="model_credit_cap", kind="max_credit", threshold=round(cap_eff, 2),
            source="scenario" if "credit_cap_chf" in ov else "default",
            label=f"Flexible credit stays within cap ({cap_eff:,.0f} CHF)",
        ),
        Constraint(
            id="model_max_dsr", kind="max_dsr", threshold=dsr_val,
            source="scenario" if "max_dsr" in ov else "default",
            label=f"Debt-service ratio stays within {dsr_val:.0%} of net income",
        ),
    ]


def summarize_many(results_by_world: Sequence[Sequence[ConstraintResult]]) -> dict:
    """Aggregate per-world ConstraintResults across n worlds into breach probabilities and percentiles."""
    n = len(results_by_world)
    if n == 0 or not results_by_world[0]:
        return {"prob_feasible": 1.0, "prob_all_met": 1.0, "items": []}
    k = len(results_by_world[0])
    items: list[dict] = []
    for j in range(k):
        col = [w[j] for w in results_by_world]
        ref = col[0]
        met_arr = np.array([r.met for r in col], dtype=float)
        breach_months = np.array([r.months_in_breach for r in col], dtype=float)
        worsts = [r.worst_value for r in col if r.worst_value is not None]
        nd = 4 if ref.kind == "max_dsr" else 2
        items.append({
            "id": ref.id, "kind": ref.kind, "source": ref.source, "threshold": ref.threshold,
            "unit": ref.unit, "label": ref.label,
            "prob_met": round(float(met_arr.mean()), 4),
            "prob_breach": round(float(1.0 - met_arr.mean()), 4),
            "mean_months_in_breach": round(float(breach_months.mean()), 2),
            "worst_p5": round(float(np.percentile(worsts, 5)), nd) if worsts else None,
            "worst_p50": round(float(np.percentile(worsts, 50)), nd) if worsts else None,
            "worst_p95": round(float(np.percentile(worsts, 95)), nd) if worsts else None,
            "provenance": "calculated",
        })
    user_idxs = [j for j, r in enumerate(results_by_world[0]) if r.source == "user"]
    feasible = [all(w[j].met for j in user_idxs) for w in results_by_world] if user_idxs else [True] * n
    all_met = [all(r.met for r in w) for w in results_by_world]
    return {
        "prob_feasible": round(float(np.mean(feasible)), 4),
        "prob_all_met": round(float(np.mean(all_met)), 4),
        "items": items,
    }
