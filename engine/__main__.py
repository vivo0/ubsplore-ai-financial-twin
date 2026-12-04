"""Uso: python -m engine P00001   (confronta il piano di base con le tre scelte di Alexia)"""
from __future__ import annotations

import sys

from contracts.models import Plan, PlannedDecision
from twin.build_state import build_state
from .registry import decision_catalog
from .simulate import simulate


def default_plans() -> list[Plan]:
    plans = [Plan(id="baseline", name="Continua come oggi")]
    for d in decision_catalog().values():
        if d.id in ("frugal", "invest_monthly"):
            continue                      # strategie: si combinano con le scelte, non sono piani a se
        plans.append(Plan(id=d.id, name=d.name, decisions=[PlannedDecision(decision_id=d.id)]))
    return plans


def main(argv=None) -> int:
    pid = (argv or sys.argv[1:] or ["P00001"])[0]
    state = build_state(pid)
    print(f"{state.identity.display_name} - stato al {state.as_of}, orizzonte 10 anni, mondo centrale\n")
    print(f"{'Piano':<38}{'Patrimonio':>12}{'Liquido':>12}{'Min liquido':>13}{'Debito max':>12}{'Senza debiti':>14}{'Controlli':>11}")
    for plan in default_plans():
        tr = simulate(state, plan)
        k = tr.kpis
        df = "mai" if k["debt_free_month_index"] is None else tr.months[int(k["debt_free_month_index"])].month
        ok = f"{tr.checks['n_checks'] - tr.checks['n_failed']}/{tr.checks['n_checks']}"
        flag = "" if tr.sustainable else f"  NON SOSTENIBILE dal {tr.unsustainable_from}"
        print(f"{plan.name:<38}{k['closing_net_worth']:>12,.0f}{k['closing_liquid_wealth']:>12,.0f}"
              f"{k['min_liquid_wealth']:>13,.0f}{k['max_debt']:>12,.0f}{df:>14}{ok:>11}{flag}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
