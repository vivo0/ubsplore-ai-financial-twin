"""Difference attribution: why two trajectories end up apart, as an exact accounting identity.

`simulate` books every month's movements in `MonthLedger`:
  flows      cash movements with sign (income, taxes, contributions, expenses, interest, one-offs)
  non_cash   changes in wealth that do not pass through cash (returns, employer pension contributions)
  transfers  moves between containers (cash <-> investments, pension, credit, loans, assets)

Every month satisfies:
  net_worth[t]  = net_worth[t-1]  + sum(flows) + sum(non_cash)
  liquid[t]     = liquid[t-1]     + sum(flows) + investment_return
                  - to_pension + loan_draw - loan_repay - debt_repay - buy_asset + sell_asset
where liquid = cash + investments - flexible credit (the engine's "liquid wealth").

Summing over months 0..until and subtracting baseline from alternative yields the exact contribution
of every ledger driver to the gap. Nothing is estimated or apportioned: the only residual is cent
rounding in the stored monthly ledger, reported explicitly.
"""
from __future__ import annotations

from typing import Literal, Optional

from contracts.models import MonthLedger, Trajectory

Measure = Literal["net_worth", "liquid_wealth"]
MEASURES: tuple[str, ...] = ("net_worth", "liquid_wealth")

_LIQUID_TRANSFERS = {
    "to_pension": -1.0,
    "from_pension": 1.0,
    "loan_draw": 1.0,
    "loan_repay": -1.0,
    "debt_repay": -1.0,
    "buy_asset": -1.0,
    "sell_asset": 1.0,
}
_LIQUID_NON_CASH = {"investment_return"}

_GROUP_LABELS = {
    "income": ("Income & salary", "Entrate e stipendio"),
    "expenses": ("Living & education expenses", "Spese di vita e studio"),
    "taxes": ("Income taxes & foreign deductions", "Imposte sul reddito e trattenute estere"),
    "social_contributions": ("Social contributions (AHV/ALV)", "Contributi sociali (AVS/AD)"),
    "pension": ("Pension (BVG/LPP)", "Previdenza (LPP)"),
    "interest": ("Interest on credit & loans", "Interessi su credito e prestiti"),
    "investment_returns": ("Investment returns", "Rendimenti degli investimenti"),
    "one_offs": ("One-off costs & inflows", "Movimenti una tantum"),
    "loans": ("Loans drawn & principal repaid", "Prestiti ricevuti e rimborsati"),
    "assets": ("Owned assets & value change", "Beni posseduti e variazione di valore"),
    "other": ("Other movements", "Altri movimenti"),
}

_FIXED = {
    "benefit:unemployment": ("income", "Unemployment benefit", "Indennita di disoccupazione"),
    "income_tax": ("taxes", "Income tax", "Imposte sul reddito"),
    "deductions_abroad": ("taxes", "Taxes & social deductions abroad", "Imposte e contributi all'estero"),
    "social_contributions": ("social_contributions", "Social contributions (AHV/AVS, ALV)", "Contributi sociali (AVS, AD)"),
    "pension_employer": ("pension", "Employer pension contributions (BVG/LPP)", "Contributi LPP del datore"),
    "to_pension": ("pension", "Own pension contributions (BVG/LPP)", "Contributi LPP propri"),
    "from_pension": ("pension", "Pillar-2 withdrawal to cash", "Prelievo LPP verso liquidita"),
    "pension_withdrawal_tax": ("taxes", "Tax on pension capital withdrawn", "Imposta sul prelievo di capitale"),
    "pension_return": ("pension", "Interest on pension savings", "Interessi sulla previdenza"),
    "investment_return": ("investment_returns", "Investment returns", "Rendimento degli investimenti"),
    "asset_value_change": ("assets", "Change in value of owned assets", "Variazione valore beni"),
    "interest:credit": ("interest", "Interest on credit facility", "Interessi sul credito"),
    "loan_draw": ("loans", "Loan amounts received", "Prestiti ricevuti"),
    "loan_repay": ("loans", "Loan principal repaid", "Capitale prestiti rimborsato"),
    "debt_repay": ("loans", "Early payoff of existing debts", "Estinzione anticipata debiti"),
    "buy_asset": ("assets", "Asset purchases", "Acquisto beni"),
    "sell_asset": ("assets", "Asset sales", "Vendita beni"),
    "expense:unexpected_provision": ("expenses", "Average unexpected costs", "Spese impreviste medie"),
    "expense:unexpected": ("expenses", "Unexpected costs", "Spese impreviste"),
}
_PREFIX = {
    "income": ("income", "Net income: {}", "Entrata netta: {}"),
    "gross": ("income", "Gross salary: {}", "Stipendio lordo: {}"),
    "expense": ("expenses", "Expense: {}", "Spesa: {}"),
    "interest": ("interest", "Loan interest: {}", "Interessi prestito: {}"),
    "one_off": ("one_offs", "One-off: {}", "Una tantum: {}"),
}


def describe_key(key: str) -> tuple[str, str, str]:
    """Return (group, label_en, label_it) for a ledger key."""
    if key in _FIXED:
        return _FIXED[key]
    prefix, _, name = key.partition(":")
    if name and prefix in _PREFIX:
        group, en, it = _PREFIX[prefix]
        shown = name.replace("_", " ") if prefix in ("income", "expense") else name
        return group, en.format(shown), it.format(shown)
    return "other", key, key


def measure_value(m: MonthLedger, measure: Measure) -> float:
    if measure == "net_worth":
        return m.net_worth
    if measure == "liquid_wealth":
        return m.cash + m.investments - (m.debt - m.loans)
    raise ValueError(f"Unknown measure: {measure}")


def _opening_value(tr: Trajectory, measure: Measure) -> float:
    o = tr.opening
    liquid = o.get("cash", 0.0) + o.get("investments", 0.0) - o.get("credit", 0.0)
    if measure == "liquid_wealth":
        return liquid
    return liquid + o.get("pension", 0.0) - o.get("fixed_debt", 0.0)


def _contributions(tr: Trajectory, until: int, measure: Measure) -> dict[str, float]:
    out: dict[str, float] = {}
    for m in tr.months[:until + 1]:
        items = list(m.flows.items())
        if measure == "net_worth":
            items += list(m.non_cash.items())
        else:
            items += [(k, v) for k, v in m.non_cash.items() if k in _LIQUID_NON_CASH]
            items += [(k, s * m.transfers[k]) for k, s in _LIQUID_TRANSFERS.items() if k in m.transfers]
        for k, v in items:
            out[k] = out.get(k, 0.0) + v
    return out


def _check_month(baseline: Trajectory, alternative: Trajectory, until_month: Optional[int]) -> int:
    n = min(len(baseline.months), len(alternative.months))
    if n == 0:
        raise ValueError("Empty trajectory")
    t = n - 1 if until_month is None else int(until_month)
    if not 0 <= t < n:
        raise ValueError(f"until_month must be between 0 and {n - 1}")
    return t


def attribute(
    baseline: Trajectory,
    alternative: Trajectory,
    until_month: Optional[int] = None,
    measure: Measure = "net_worth",
) -> dict:
    """Exact accounting decomposition of (alternative - baseline) over months 0..until_month."""
    t = _check_month(baseline, alternative, until_month)
    b_val = measure_value(baseline.months[t], measure)
    a_val = measure_value(alternative.months[t], measure)
    total_delta = round(a_val - b_val, 2)
    opening_delta = round(_opening_value(alternative, measure) - _opening_value(baseline, measure), 2)

    b_c = _contributions(baseline, t, measure)
    a_c = _contributions(alternative, t, measure)
    all_keys = sorted(set(b_c) | set(a_c))

    by_item: list[dict] = []
    group_acc: dict[str, list[float]] = {}
    for k in all_keys:
        bv, av = b_c.get(k, 0.0), a_c.get(k, 0.0)
        dv = av - bv
        group, label_en, label_it = describe_key(k)
        acc = group_acc.setdefault(group, [0.0, 0.0, 0.0])
        acc[0] += bv
        acc[1] += av
        acc[2] += dv
        if abs(dv) >= 0.01:
            by_item.append({
                "key": k, "group": group, "label_en": label_en, "label_it": label_it,
                "baseline": round(bv, 2), "alternative": round(av, 2), "delta": round(dv, 2),
            })

    by_item.sort(key=lambda r: -abs(r["delta"]))
    by_group: list[dict] = []
    for g, (bv, av, dv) in group_acc.items():
        if abs(dv) >= 0.01:
            gen, git = _GROUP_LABELS.get(g, (g, g))
            by_group.append({
                "group": g, "label_en": gen, "label_it": git,
                "baseline": round(bv, 2), "alternative": round(av, 2), "delta": round(dv, 2),
            })
    by_group.sort(key=lambda r: -abs(r["delta"]))

    attributed_sum = round(sum(a_c.get(k, 0.0) - b_c.get(k, 0.0) for k in all_keys), 2)
    residual = round(total_delta - opening_delta - attributed_sum, 2)

    return {
        "measure": measure,
        "until_month": t,
        "until_date": alternative.months[t].month,
        "baseline_value": round(b_val, 2),
        "alternative_value": round(a_val, 2),
        "total_delta": total_delta,
        "opening_delta": opening_delta,
        "attributed_sum": attributed_sum,
        "residual": residual,
        "by_group": by_group,
        "by_item": by_item,
        "top_positive": [r for r in by_item if r["delta"] > 0][:4],
        "top_negative": [r for r in by_item if r["delta"] < 0][:4],
        "provenance": "calculated",
    }


def attribution_summary(baseline: Trajectory, alternative: Trajectory, until_month: Optional[int] = None) -> dict:
    """End-of-horizon net-worth & liquidity attribution, plus widest liquidity dip attribution (Interaction #6)."""
    nw = attribute(baseline, alternative, until_month=until_month, measure="net_worth")
    liq = attribute(baseline, alternative, until_month=until_month, measure="liquid_wealth")

    n = min(len(baseline.months), len(alternative.months))
    gaps = [measure_value(alternative.months[i], "liquid_wealth") - measure_value(baseline.months[i], "liquid_wealth")
            for i in range(n)]
    dip_t = min(range(n), key=lambda i: gaps[i])
    dip = attribute(baseline, alternative, until_month=dip_t, measure="liquid_wealth") if gaps[dip_t] < -0.5 else None

    return {
        "baseline_plan_id": baseline.plan_id,
        "alternative_plan_id": alternative.plan_id,
        "net_worth": nw,
        "liquid_wealth": liq,
        "widest_liquidity_dip": dip,
        "provenance": "calculated",
    }
