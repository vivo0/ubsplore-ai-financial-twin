"""Retirement lives in the engine, macro assumptions reach the simulated worlds, loans show their capital."""
import json

from fastapi.testclient import TestClient

from api.main import app
import pytest
from contracts.models import Plan
from engine.registry import default_assumptions
from engine.simulate import retirement_month, simulate
from twin.build_state import build_state
from twin.sources import profiles

client = TestClient(app)
BASE = Plan(id="baseline", name="Carry on as today")


def _working(age: int):
    df = profiles()
    row = df[(df.age_at_start == age) & (df.employment_status == "employed")].iloc[0]
    return build_state(row.profile_id)


def test_people_do_not_all_retire_at_the_same_age():
    a = default_assumptions()
    ages = set()
    for pid in profiles().profile_id[:200]:
        state = build_state(pid)
        t = retirement_month(state, a, explicit=False)
        if t is not None:
            age = state.identity.age + t / 12
            assert a["retirement_age"] - a["retirement_age_spread"] - 0.05 <= age <= a["retirement_age"] + a["retirement_age_spread"] + 0.05
            ages.add(round(age, 1))
    assert len(ages) > 10


def test_retirement_replaces_work_income_in_every_plan_including_the_baseline():
    state = _working(58)
    t = retirement_month(state, default_assumptions(), explicit=False)
    assert t is not None and 12 < t < 119
    tr = simulate(state, BASE)
    before, after = tr.months[t - 1], tr.months[t]
    assert "income:salary_or_support" in before.flows and "income:pension" not in before.flows
    assert "income:salary_or_support" not in after.flows and after.flows["income:pension"] > 0
    assert after.income_net < before.income_net
    assert tr.checks["n_failed"] == 0
    assert any("Retirement" in e for e in after.events)


def test_a_stated_retirement_age_is_used_exactly():
    state = _working(58)
    tr = simulate(state, Plan(id="p", name="p", overrides={"retirement_age": 62}))
    t = round((62 - state.identity.age) * 12)
    assert "income:pension" not in tr.months[t - 1].flows and "income:pension" in tr.months[t].flows
    assert tr.assumptions_used["retirement_age_used"] == 62


def test_someone_already_retired_is_left_as_observed():
    df = profiles()
    state = build_state(df[df.employment_status == "retired"].iloc[0].profile_id)
    assert retirement_month(state, default_assumptions(), explicit=False) is None
    assert all("income:pension" not in m.flows for m in simulate(state, BASE, horizon=24).months)


def test_macro_assumptions_move_the_simulated_worlds_too():
    plans = [{"id": "b", "name": "b"}, {"id": "i", "name": "i", "overrides": {"inflation_annual": 0.05}}]
    r = client.post("/futures", json={"profile_id": "P00001", "plans": plans, "n": 20, "monthly_ranges": True}).json()
    low, high = (r["plans"][k]["monthly_ranges"]["expenses"]["p25"][-1] for k in ("b", "i"))
    assert high > low * 1.2
    assert r["checks_failed"] == 0


def test_world_panel_follows_the_path_assumptions():
    ref = client.get("/world").json()["series"]["prices"]["p25"][60]
    moved = client.get("/world", params={"assumptions": json.dumps({"inflation_annual": 0.05})}).json()["series"]["prices"]["p25"][60]
    assert moved > ref + 0.1
    assert client.get("/world", params={"assumptions": "[1]"}).status_code == 422


def test_loan_capital_is_visible_in_the_monthly_ranges():
    loan = [{"kind": "loan", "label": "Car loan", "amount": 20000, "rate": 0.05, "term_months": 48, "start": 6}]
    r = client.post("/futures", json={"profile_id": "P00001", "plans": [{"id": "l", "name": "l", "actions": loan}],
                                      "n": 10, "monthly_ranges": True}).json()
    bands = r["plans"]["l"]["monthly_ranges"]
    assert bands["one_off:Loan paid out"]["p25"][6] == 20000
    assert bands["one_off:Loan repayment (capital)"]["p75"][8] < 0


def test_validate_drops_what_does_not_apply_to_the_profile():
    profile = {"name": "T", "age": 30, "residence": "Zurich", "goals": [],
               "finances": {"employment": "employed", "items": [
                   {"kind": "income", "amount": 4200.0, "period": "monthly"},
                   {"kind": "total_expenses", "amount": 3000.0, "period": "monthly"}]}}
    actions = [{"kind": "change", "op": "scale", "target": "restaurants", "factor": 0.8}]
    r = client.post("/validate", json={"profile_id": "personal", "personal_profile": profile, "actions": actions}).json()
    assert r["actions"] == [] and r["warnings"]


def test_react_build_is_served_and_calls_the_api_under_its_prefix():
    assert client.get("/api/health").json()["status"] == "ok"
    assert client.post("/api/compare", json={"profile_id": "P00001", "plans": [{"id": "b", "name": "b"}]}).status_code == 200
    for path in ("/", "/legacy", "/map", "/classic"):
        r = client.get(path)
        assert r.status_code == 200 and "text/html" in r.headers["content-type"]
    assert client.get("/no-such-file.js").status_code == 404


def test_backend_accepts_the_four_interface_languages(monkeypatch):
    from ai import composer
    seen = {}

    def fake(system, user, schema, name, **kw):
        seen["user"] = user
        return {"plan_name": "Sparen", "understood_as": "u", "not_supported": "", "city": "Berlin", "actions": [],
                "end_previous": [], "assumptions": [], "goals": [
                    {"name": "Haus", "low_chf": 50000, "high_chf": 80000, "month": 60}]}, {}

    monkeypatch.setattr(composer, "call_json", fake)
    monkeypatch.setattr("api.main.ai_available", lambda: True)
    body = {"profile_id": "P00001", "question": "Ich will ein Haus kaufen", "explain": False}
    first = client.post("/ai/ask", json={**body, "lang": "de"}).json()
    assert "DEUTSCH" in seen["user"] and first["city"] == "Berlin"
    second = client.post("/ai/ask", json={**body, "lang": "fr", "question": "Je veux une maison"}).json()
    ids = [g["goal_id"] for g in first["plan"]["goals"] + second["plan"]["goals"]]
    assert len(ids) == 2 and len(set(ids)) == 2          # same month, different requests: never the same id
    assert client.post("/ai/ask", json={**body, "lang": "es"}).status_code == 422


def _loan(**kw):
    from contracts.models import Action
    return Action(kind="loan", label="Mortgage", amount=120000, rate=0.02, term_months=120, start=0, **kw)


def test_mortgage_repayment_types_and_floating_rate():
    from engine.worlds import load_world
    from twin.build_state import build_state
    state = build_state("P00003")
    run = lambda act, **kw: simulate(state, Plan(id="m", name="m", actions=[act]), horizon=60, **kw)  # noqa: E731
    only_interest, linear, annuity = run(_loan(amortization="interest_only")), run(_loan(amortization="linear")), run(_loan())
    assert only_interest.months[-1].loans == 120000                                    # capital never repaid
    assert only_interest.months[5].flows["interest:Mortgage"] == -200.0                # 2% a year on 120'000
    assert [m.transfers["loan_repay"] for m in linear.months[1:4]] == [1000.0] * 3     # 120'000 over 120 months
    assert linear.months[10].flows["interest:Mortgage"] < linear.months[40].flows["interest:Mortgage"] < 0
    assert annuity.months[1].transfers["loan_repay"] < annuity.months[40].transfers["loan_repay"]
    world = load_world(7, 60)
    floating = run(_loan(amortization="interest_only", rate_basis="short_rate_plus"), world=world)
    for t in (3, 30):                                                                  # short rate + the 2% margin
        assert floating.months[t].flows["interest:Mortgage"] == pytest.approx(
            -120000 * (max(world.short_rate[t], 0) + 0.02) / 12, abs=0.01)
    for tr in (only_interest, linear, annuity, floating):
        assert tr.checks["n_failed"] == 0


def test_pension_withdrawal_moves_money_and_pays_its_tax():
    from contracts.models import Action
    from twin.build_state import build_state
    state = build_state("P00003").model_copy(deep=True)
    state.buckets.pension.value = 50000.0          # the synthetic profiles start with no pension savings
    take = Action(kind="transfer", target="from_pension", label="Home equity", amount=20000, start=2)
    tr = simulate(state, Plan(id="w", name="w", actions=[take]), horizon=24)
    base = simulate(state, Plan(id="b", name="b"), horizon=24)
    m = tr.months[2]
    assert m.transfers["from_pension"] == 20000 and m.flows["pension_withdrawal_tax"] == -1200.0
    assert m.cash - base.months[2].cash == pytest.approx(18800, abs=0.01)
    # only the tax is a cost, plus the month of pension interest the money no longer earns
    assert -1230 < m.net_worth - base.months[2].net_worth <= -1200
    assert tr.checks["n_failed"] == 0
    greedy = simulate(state, Plan(id="g", name="g", actions=[take.model_copy(update={"amount": 1e9})]), horizon=24)
    assert greedy.months[2].pension < 1000 and greedy.checks["n_failed"] == 0          # capped at what is there


def test_composer_can_write_a_swiss_mortgage(monkeypatch):
    from ai import composer

    def act(**kw):
        base = {"kind": "loan", "label": "x", "start_month": 0, "end_month": None, "condition": "always", "amount": None,
                "currency": "CHF", "direction": "out", "cadence": "monthly", "months_of_year": [], "index": "none",
                "category": "", "essential": False, "target": "", "op": "none", "factor": None, "gross_annual": None,
                "share": 1, "growth_real": None, "tax_region": "CH-VD", "replaces_current_income": False,
                "job_secured": False, "rate": None, "term_months": None, "amortization": "annuity",
                "rate_basis": "fixed", "refs": [], "number_source": "user"}
        return {**base, **kw}

    raw = {"plan_name": "Casa", "understood_as": "u", "city": "", "not_supported": "", "goals": [], "limits": [],
           "end_previous": [], "assumptions": [], "actions": [
               act(kind="asset", label="Home", amount=600000, refs=[{"field": "rate", "key": "home_value_growth"}]),
               act(kind="transfer", label="Pension", target="from_pension", amount=30000),
               act(label="1st mortgage", amount=400000, term_months=360, amortization="interest_only",
                   rate_basis="short_rate_plus", refs=[{"field": "rate", "key": "mortgage_spread_saron"}]),
               act(label="2nd mortgage", amount=80000, rate=0.02, amortization="linear",
                   refs=[{"field": "term_months", "key": "mortgage_amortization_months"}])]}
    monkeypatch.setattr(composer, "call_json", lambda *a, **k: (raw, {}))
    monkeypatch.setattr("api.main.ai_available", lambda: True)
    out = client.post("/ai/ask", json={"profile_id": "P00003", "question": "Compro casa da 600000 con ipoteca SARON",
                                       "explain": False, "lang": "it"}).json()
    kinds = [(a["kind"], a.get("amortization"), a.get("rate_basis")) for a in out["plan"]["actions"]]
    assert ("loan", "interest_only", "short_rate_plus") in kinds and ("loan", "linear", "fixed") in kinds
    assert any(a["target"] == "from_pension" for a in out["plan"]["actions"]) and not out["warnings"]
    texts = " | ".join(d["text"] for d in out["actions"])
    assert "tasso a breve + 0.9%" in texts and "solo interessi" in texts and "prelievo dalla previdenza" in texts
    plan = out["comparison"]["plans"][-1]
    assert plan["checks"]["n_failed"] == 0 and plan["series"]["loans"][0] == 480000


def test_a_home_carries_its_costs_and_the_banks_view():
    from contracts.models import Action
    from twin.build_state import build_state
    state = build_state("P00003")

    def buy(price, salary):
        return Plan(id="h", name="h", actions=[
            Action(kind="job", label="Job", gross_annual=salary, start=0, replaces=["salary_or_support"], secured=True),
            Action(kind="asset", label="Home", amount=price, start=6,
                   refs={"rate": "@home_value_growth", "purchase_cost_rate": "@home_purchase_cost_rate",
                         "upkeep_rate": "@home_maintenance_rate"}),
            Action(kind="loan", label="1st", amount=price * 2 / 3, rate=0.02, term_months=360, amortization="interest_only", start=6),
            Action(kind="loan", label="2nd", amount=price * 2 / 15, rate=0.02, term_months=180, amortization="linear", start=6)])

    tr = simulate(state, buy(600000, 150000), horizon=24)
    assert tr.months[6].flows["one_off:Home: purchase costs"] == -18000.0            # 3% of the price
    assert tr.months[7].flows["expense:upkeep"] == pytest.approx(-600000 * 0.01 / 12, rel=0.01)
    assert tr.checks["n_failed"] == 0
    (c,) = tr.lending_checks
    # 480'000 at the notional 5% + 1% upkeep + 80'000 over 15 years, against 150'000 gross
    assert c["yearly_cost"] == pytest.approx(24000 + 6000 + 80000 / 15, abs=1) and c["cost_share"] == pytest.approx(0.2356, abs=0.005)
    assert c["affordable"] and c["own_funds_met"] and c["own_funds_share"] == pytest.approx(0.2, abs=0.001) and not c["income_estimated"]
    tight = simulate(state, buy(900000, 90000), horizon=24).lending_checks[0]
    assert not tight["affordable"] and tight["cost_share"] > 0.5
    car = Plan(id="c", name="c", actions=[Action(kind="asset", label="Car", amount=20000, rate=-0.15, start=3),
                                          Action(kind="loan", label="Car loan", amount=20000, rate=0.05, term_months=48, start=3)])
    assert simulate(state, car, horizon=24).lending_checks == []                     # a car loan is not a mortgage
    packed = client.post("/compare", json={"profile_id": "P00003", "plans": [buy(900000, 90000).model_dump()]}).json()
    assert packed["plans"][0]["lending_checks"][0]["affordable"] is False
