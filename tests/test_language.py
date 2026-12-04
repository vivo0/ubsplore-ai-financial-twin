"""Il linguaggio del motore (azioni) deve bastare: le scelte d'esempio riscritte come azioni
danno gli stessi numeri del vecchio catalogo, e i mattoni nuovi rispettano le identita contabili."""
import pytest

from contracts.models import Action, Plan, PlannedDecision
from engine.registry import example_actions, examples
from engine.simulate import Dice, simulate
from twin.build_state import build_state


@pytest.fixture(scope="module")
def state():
    return build_state("P00001")


@pytest.mark.parametrize("ex", list(examples()))
@pytest.mark.parametrize("t0", [0, 17])
@pytest.mark.parametrize("seed", [None, 3])
def test_examples_match_old_catalog(state, ex, t0, seed):
    dice = lambda: None if seed is None else Dice.roll(seed, 5, 120)  # noqa: E731
    old = simulate(state, Plan(id="o", name="o", decisions=[PlannedDecision(decision_id=ex, start_month=t0)]), dice=dice())
    new = simulate(state, Plan(id="n", name="n", actions=example_actions(ex, t0)), dice=dice())
    assert [m.net_worth for m in new.months] == [m.net_worth for m in old.months]
    assert [m.cash for m in new.months] == [m.cash for m in old.months]
    assert new.kpis == old.kpis and new.checks["n_failed"] == 0


def run(state, actions, **kw):
    tr = simulate(state, Plan(id="x", name="x", actions=[Action(**a) for a in actions]), **kw)
    assert tr.checks["n_failed"] == 0, tr.checks
    return tr


JOB = {"kind": "job", "gross_annual": 70000, "replaces": ["salary_or_support"]}


def test_loan_and_asset_keep_identities(state):
    base = run(state, [JOB])
    tr = run(state, [JOB,
                     {"kind": "asset", "label": "Auto", "amount": 15000, "rate": -0.15, "start": 12},
                     {"kind": "loan", "label": "Leasing", "amount": 15000, "rate": 0.05, "term_months": 48, "start": 12}])
    m = tr.months
    assert m[11].assets == 0 and m[12].assets == 15000 and m[12].loans == 15000
    assert m[12].net_worth == pytest.approx(base.months[12].net_worth, abs=1)      # comprare a debito non cambia il patrimonio quel mese
    assert m[61].loans == 0 and 0 < m[-1].assets < 15000
    assert tr.kpis["closing_net_worth"] < base.kpis["closing_net_worth"]          # interessi e svalutazione costano


def test_change_on_income_jobs_and_condition(state):
    base = run(state, [JOB])
    raise_ = run(state, [JOB, {"kind": "change", "target": "jobs", "op": "scale", "factor": 1.1, "start": 36}])
    assert raise_.months[35].income_net == base.months[35].income_net
    assert raise_.months[36].income_net > base.months[36].income_net
    room = run(state, [{"kind": "change", "target": "housing_rent", "op": "scale", "factor": 0.5, "start": 6, "end": 18}])
    assert room.months[6].flows["expense:housing_rent"] == pytest.approx(room.months[5].flows["expense:housing_rent"] / 2, rel=0.01)
    assert room.months[18].flows["expense:housing_rent"] < room.months[17].flows["expense:housing_rent"] * 1.9
    frugal = run(state, [JOB, {"kind": "change", "target": "non_essential", "op": "scale", "factor": 0.5, "condition": "while_in_debt"}])
    assert frugal.kpis["debt_free_month_index"] <= base.kpis["debt_free_month_index"]
    last = frugal.months[-1]
    assert not last.in_credit and last.flows["expense:restaurants"] == pytest.approx(base.months[-1].flows["expense:restaurants"])


def test_extra_income_flow_and_once(state):
    tr = run(state, [{"kind": "flow", "direction": "in", "amount": 400, "category": "tutoring", "index": "none"},
                     {"kind": "flow", "cadence": "once", "amount": 3000, "start": 5, "label": "Laptop"}])
    assert tr.months[0].flows["income:tutoring"] == 400 and tr.months[100].flows["income:tutoring"] == 400
    assert tr.months[5].flows["one_off:Laptop"] == -3000
