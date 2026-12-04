import time

import pytest

from contracts.models import Plan, PlannedDecision
from engine.__main__ import default_plans
from engine.registry import default_assumptions
from engine.simulate import simulate
from twin.build_state import build_state
from twin.sources import profiles

JOB = {"salary_master_gross": 60000, "master_premium": 0.0, "master_premium_sd": 0.0, "salary_entry_growth_real": 0.02}
FLAT = {**JOB, "inflation_annual": 0.0, "wage_growth_real_macro": 0.0, "short_rate_annual": 0.0,
        "loan_spread_annual": 0.0, "include_expected_unexpected": 0, "credit_cap_chf": 1e9}


@pytest.fixture(scope="module")
def alexia():
    return build_state("P00001")


def plan(d=None, **ov):
    return Plan(id=d or "baseline", name=d or "baseline",
                decisions=[PlannedDecision(decision_id=d)] if d else [], overrides=ov)


def test_deterministic(alexia):
    assert simulate(alexia, plan("master")).model_dump() == simulate(alexia, plan("master")).model_dump()


def test_hand_calculation_flat_world(alexia):
    """Senza inflazione ne interessi, 12 mesi di base si calcolano a mano."""
    tr = simulate(alexia, plan(), assumptions=FLAT, horizon=12)
    inc = sum(x.monthly_chf for x in alexia.income) * 12
    exp = sum(x.monthly_chf for x in alexia.expenses if x.kind != "scheduled") * 12
    exp += sum(x.amount_per_occurrence_chf * len(x.schedule_months) for x in alexia.expenses if x.kind == "scheduled")
    expected = -16741.11 + inc - exp
    assert tr.kpis["closing_net_worth"] == pytest.approx(expected, abs=0.05)


def test_hand_calculation_interest(alexia):
    """Primo mese: interesse = debito iniziale x tasso / 12."""
    tr = simulate(alexia, plan(), horizon=1)
    a = default_assumptions()
    expected = -16741.11 * (a["short_rate_annual"] + a["loan_spread_annual"]) / 12
    assert tr.months[0].flows["interest:credit"] == pytest.approx(expected, abs=0.01)


def test_prices_compound(alexia):
    tr = simulate(alexia, plan(), assumptions={"inflation_annual": 0.02}, horizon=121 - 1)
    food = [-m.flows["expense:groceries"] for m in tr.months]
    assert food[108] == pytest.approx(food[0] * 1.02 ** 9, abs=0.01)


def test_rent_is_a_contract_amount(alexia):
    """Rent stays fixed within the year and steps once a year by the stated share of inflation."""
    tr = simulate(alexia, plan(), assumptions={"inflation_annual": 0.02}, horizon=120)
    rent = [-m.flows["expense:housing_rent"] for m in tr.months]
    assert rent[0] == rent[11] == pytest.approx(900)
    assert rent[12] == rent[23] == pytest.approx(900 * (1 + 0.4 * 0.02), abs=0.01)
    fixed = simulate(alexia, plan(), assumptions={"inflation_annual": 0.02, "rent_inflation_passthrough": 0.0}, horizon=120)
    assert all(-m.flows["expense:housing_rent"] == pytest.approx(900) for m in fixed.months)


def test_opening_loan_does_not_change_net_worth(alexia):
    tr = simulate(alexia, plan(), horizon=1)
    assert tr.opening["cash"] == 0 and tr.opening["credit"] == 16741.11


def test_checks_pass_and_constraint_is_reported(alexia):
    for p in default_plans():
        tr = simulate(alexia, p)
        assert tr.checks["n_failed"] == 0 and tr.checks["n_checks"] == 600
    base = simulate(alexia, plan())
    assert not base.sustainable and base.unsustainable_from is not None
    assert base.kpis["max_debt"] <= default_assumptions()["credit_cap_chf"] + 0.01
    assert simulate(alexia, plan("work_now")).sustainable


def test_directions_make_sense(alexia):
    nw = lambda **ov: simulate(alexia, plan("master", **ov)).kpis["closing_net_worth"]  # noqa: E731
    assert nw(tuition_semester=4000) < nw()
    assert nw(salary_master_gross=90000) > nw()
    work = lambda **ov: simulate(alexia, plan("work_now", **ov)).kpis["closing_net_worth"]  # noqa: E731
    assert work(master_premium=0.0) > work() > work(master_premium=0.25)
    assert nw(loan_spread_annual=0.10) < nw()
    assert nw(master_duration_months=36) < nw()


def test_decision_timing(alexia):
    late = Plan(id="late", name="late", decisions=[PlannedDecision(decision_id="work_now", start_month=12)])
    tr = simulate(alexia, late)
    assert not any(k.startswith("gross:") for k in tr.months[11].flows)
    assert any(k.startswith("gross:") for k in tr.months[12].flows)
    assert "income:salary_or_support" not in tr.months[12].flows
    assert tr.kpis["closing_net_worth"] < simulate(alexia, plan("work_now")).kpis["closing_net_worth"]


def test_gross_to_net(alexia):
    m = simulate(alexia, plan("work_now"), assumptions=FLAT, horizon=1).months[0]
    gross = m.flows["gross:Impiego a tempo pieno"]
    assert gross == pytest.approx(5000)
    assert m.flows["social_contributions"] == pytest.approx(-5000 * 0.064)
    assert m.flows["income_tax"] == pytest.approx(-5000 * 0.095)
    assert "to_pension" not in m.transfers          # ha 22 anni: previdenza dai 25


def test_every_profile_passes_checks():
    t = time.time()
    for pid in profiles()["profile_id"]:
        tr = simulate(build_state(pid, include_history=False), plan())
        assert tr.checks["n_failed"] == 0, (pid, tr.checks["failed"])
    assert time.time() - t < 120


def test_pension_follows_bvg_rules():
    from engine.simulate import _bvg_employee_monthly
    a = default_assumptions()
    assert _bvg_employee_monthly(80000, 24, a) == 0                       # prima dei 25 anni
    assert _bvg_employee_monthly(20000, 30, a) == 0                       # sotto la soglia d'entrata
    assert _bvg_employee_monthly(80000, 30, a) == pytest.approx((80000 - 26460) * 0.07 / 2 / 12)
    assert _bvg_employee_monthly(200000, 50, a) == pytest.approx((90720 - 26460) * 0.15 / 2 / 12)


def test_credit_rate_never_exceeds_legal_maximum(alexia):
    tr = simulate(alexia, plan(), assumptions={"short_rate_annual": 0.08}, horizon=1)
    assert tr.months[0].flows["interest:credit"] == pytest.approx(-16741.11 * 0.10 / 12, abs=0.01)


def test_dice_are_reproducible_and_shared(alexia):
    from engine.simulate import Dice
    d1, d2 = Dice.roll(0, 7, 120), Dice.roll(0, 7, 120)
    assert d1 == d2 and Dice.roll(0, 8, 120) != d1
    a = simulate(alexia, plan("work_now"), dice=d1)
    b = simulate(alexia, plan("work_now"), dice=d2)
    assert a.model_dump() == b.model_dump() and a.checks["n_failed"] == 0


def test_job_loss_pays_benefit_then_nothing(alexia):
    from engine.simulate import Dice
    h = 40
    d = Dice(find=[0.0] + [1.0] * (h - 1), loss=[1.0] * 5 + [0.0] + [1.0] * (h - 6), unexp=[1.0] * h, amt=[0.0] * h, z_salary=0.0)
    tr = simulate(alexia, plan("work_now"), assumptions=FLAT, horizon=h, dice=d)
    m = tr.months
    assert "gross:Impiego a tempo pieno" in m[4].flows
    assert m[5].flows["benefit:unemployment"] == pytest.approx(5000 * (1.02) ** (4 / 12) * 0.70, rel=1e-6)
    assert "benefit:unemployment" in m[16].flows and "benefit:unemployment" not in m[17].flows
    assert tr.kpis["months_unemployed"] == h - 5 and tr.checks["n_failed"] == 0


def test_search_delay_keeps_old_income(alexia):
    from engine.simulate import Dice
    d = Dice(find=[1.0, 1.0, 0.0] + [1.0] * 9, loss=[1.0] * 12, unexp=[1.0] * 12, amt=[0.0] * 12, z_salary=0.0)
    m = simulate(alexia, plan("work_now"), horizon=12, dice=d).months
    assert "income:salary_or_support" in m[1].flows and not any(k.startswith("gross:") for k in m[1].flows)
    assert "income:salary_or_support" not in m[2].flows and any(k.startswith("gross:") for k in m[2].flows)


def test_entry_salary_derives_from_master_premium(alexia):
    from engine.simulate import Dice
    tr = simulate(alexia, plan("work_now"), assumptions={"salary_master_gross": 80000, "master_premium": 0.10}, horizon=1)
    assert tr.months[0].flows["gross:Impiego a tempo pieno"] == pytest.approx(80000 * 0.9 / 12)
    h = 1
    d = Dice(find=[0.0], loss=[1.0], unexp=[1.0], amt=[0.0], z_salary=0.0, z_premium=1.0)
    tr = simulate(alexia, plan("work_now"), assumptions={"salary_master_gross": 80000, "master_premium": 0.10, "master_premium_sd": 0.05}, horizon=h, dice=d)
    assert tr.months[0].flows["gross:Impiego a tempo pieno"] == pytest.approx(80000 * 0.85 / 12)
