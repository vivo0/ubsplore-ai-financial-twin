"""Comprehensive boundary, stability, accounting, and compliance regression tests.

Covers all 9 mandatory boundary tests from evaluation/technical-validation.md §5
plus the P0/P1 compliance and edge-case fixes verified on ferdinando/cleaning-financial-twin.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from ai import composer, explainer
from ai.llm import LLMError
from api.main import app
from contracts.models import Action, Plan, PlannedDecision
from engine.language import describe, validate
from engine.registry import default_assumptions
from engine.simulate import simulate
from twin.build_state import build_state

client = TestClient(app)


@pytest.fixture(scope="module")
def alexia():
    return build_state("P00001")


@pytest.fixture(scope="module")
def borrower():
    """P00013 has an opening personal_loan in Data/synthetic-liabilities.csv."""
    return build_state("P00013")


# --- 1. Zero income + DSR zero-division safety ---
def test_zero_income_and_dsr_safe(borrower):
    plan = Plan(
        id="zero_inc", name="Zero income",
        actions=[Action(kind="change", target="salary_or_support", op="stop", start=0)],
    )
    tr = simulate(borrower, plan, horizon=24)
    assert tr.checks["n_failed"] == 0
    assert tr.months[0].income_net == 0.0
    assert tr.months[0].debt_service_ratio is None
    assert tr.months[0].dsr_breach is True
    assert tr.kpis["months_dsr_breach"] >= 1


# --- 2. Zero interest rate (0% amortizing loan + 0% equity return) ---
def test_zero_interest_loan_and_zero_equity_return(alexia):
    plan = Plan(
        id="zero_rate", name="0% loan",
        actions=[Action(kind="loan", label="Family 0% loan", amount=12000, rate=0.0, term_months=24, start=0)],
    )
    tr = simulate(alexia, plan, assumptions={"equity_return_annual": 0.0, "short_rate_annual": 0.0, "loan_spread_annual": 0.0}, horizon=36)
    assert tr.checks["n_failed"] == 0
    assert tr.months[0].loans == pytest.approx(12000.0)
    assert tr.months[1].loans == pytest.approx(11500.0)
    assert tr.months[24].loans == 0.0


# --- 3. Negative investment return (-20%) + invalid return <= -1.0 rejected cleanly ---
def test_negative_equity_return_and_invalid_bound(borrower):
    tr_pos = simulate(borrower, Plan(id="p", name="p"), assumptions={"equity_return_annual": 0.05}, horizon=24)
    tr_neg = simulate(borrower, Plan(id="n", name="n"), assumptions={"equity_return_annual": -0.20}, horizon=24)
    assert tr_neg.checks["n_failed"] == 0
    assert tr_neg.months[-1].investments < tr_pos.months[-1].investments
    r = client.post("/simulate", json={"profile_id": "P00001", "assumptions": {"equity_return_annual": -1.5}})
    assert r.status_code == 422


# --- 4. Existing synthetic-liabilities.csv debts actually amortize to 0 ---
def test_existing_csv_liability_amortizes(borrower):
    assert len(borrower.buckets.debts) > 0
    initial = sum(d.principal_chf for d in borrower.buckets.debts)
    tr = simulate(borrower, Plan(id="base", name="base"), assumptions={"existing_debt_term_months": 36}, horizon=48)
    assert tr.checks["n_failed"] == 0
    assert tr.months[0].loans < initial
    assert tr.months[35].loans == 0.0


# --- 5. Annual bonus with occurrences_per_year=0.5 is NOT doubled ---
def test_annual_bonus_not_doubled():
    p12 = build_state("P00012", include_history=False)
    bonus = next(x for x in p12.income if x.category == "annual_bonus")
    assert bonus.occurrences_per_year == 0.5
    tr = simulate(p12, Plan(id="b", name="b"), assumptions={"inflation_annual": 0.0, "wage_growth_real_macro": 0.0}, horizon=12)
    dec_bonus = sum(m.flows.get("income:annual_bonus", 0.0) for m in tr.months)
    assert dec_bonus == pytest.approx(bonus.amount_per_occurrence_chf * 0.5, rel=1e-3)


# --- 6. Multi-currency USD support + FX sensitivity ---
def test_usd_currency_supported_and_fx_sensitive(alexia):
    plan = Plan(
        id="us_master", name="US Master",
        actions=[Action(kind="flow", label="US tuition", amount=40000, direction="out", cadence="yearly", months=[9], currency="USD", start=0, end=24)],
    )
    tr_low = simulate(alexia, plan, assumptions={"fx_usd_chf": 0.80}, horizon=24)
    tr_high = simulate(alexia, plan, assumptions={"fx_usd_chf": 1.00}, horizon=24)
    assert tr_low.checks["n_failed"] == 0 and tr_high.checks["n_failed"] == 0
    assert tr_low.kpis["closing_net_worth"] > tr_high.kpis["closing_net_worth"]


# --- 7. Real CHF (inflation-adjusted) outputs exposed and differ under inflation ---
def test_real_chf_kpis_present(alexia):
    tr = simulate(alexia, Plan(id="w", name="w", decisions=[PlannedDecision(decision_id="work_now")]),
                  assumptions={"inflation_annual": 0.03}, horizon=120)
    assert tr.months[-1].price_index > 1.3
    assert tr.kpis["closing_net_worth_real"] < tr.kpis["closing_net_worth"]


# --- 8. Missing input handling & language.validate() / describe() ---
def test_validate_handles_missing_inputs_and_canton_fallback(alexia):
    acts = [
        Action(kind="flow", label="No amount"),
        Action(kind="job", label="Zurich job", gross_annual=80000, tax_region="CH-ZH"),
    ]
    valid, warns = validate(acts, alexia)
    assert len(valid) == 1
    assert any("amount" in w for w in warns)
    assert any("CH-ZH" in w for w in warns)
    # describe() works directly with default_assumptions() without manually injecting salary_entry_gross
    d = describe(Action(kind="job", label="Entry", refs={"gross_annual": "@salary_entry_gross"}), "2027-01", default_assumptions(), lang="en")
    assert "CHF" in d["text"]


# --- 9. Explainer closes 0-12 & decimal digit bypass (4.5%, 8%, 5 years) ---
def test_explainer_rejects_small_and_decimal_digits(monkeypatch):
    facts = [{"id": "F1", "label": "closing net worth", "value": "100'000 CHF"}]
    for bad in ("Inflation is 4.5% per year.", "It takes 5 years to reach {{F1}}.", "Rate is 8%."):
        monkeypatch.setattr(explainer, "call_json", lambda *a, _b=bad, **k: ({"text": _b}, {}))
        with pytest.raises(LLMError):
            explainer.explain("What if inflation rises?", facts, lang="en")


# --- 10. Compliance, attribution, no guessed plan without the model, isolated assumption-only counterfactual & export ---
def test_compliance_ask_and_export(monkeypatch):
    # Provenance & no "UBS (ipotesi)" lender
    tw = client.get("/twin/P00001").json()
    assert all("UBS" not in adj["lender"] for adj in tw["opening_adjustments"])
    assert any("synthetic data used for ubs challenge" in n.lower() for n in tw["notes"])

    # Without the language model the API says so: it never guesses a plan from keywords
    monkeypatch.setattr("api.main.ai_available", lambda: False)
    r_off = client.post("/ai/ask", json={"profile_id": "P00001", "question": "I stop working for a year", "lang": "en"})
    assert r_off.status_code == 503
    monkeypatch.setattr("api.main.ai_available", lambda: True)

    def boom(*a, **k):
        raise LLMError("HTTP 429")
    monkeypatch.setattr(composer, "compose", boom)
    assert client.post("/ai/ask", json={"profile_id": "P00001", "question": "I stop working for a year", "lang": "en"}).status_code == 502

    # Assumption-only question: baseline keeps the current assumptions, only the alternative gets the new one.
    # If the explanation model fails, the summary is built from engine numbers.
    def only_inflation(question, state, start_month, **k):
        return {"plan": Plan(id="ask", name="Inflation 4%"), "new_actions": [], "kept_actions": [], "ended": [],
                "assumptions": {"inflation_annual": 0.04}, "understood_as": "Inflation at 4%", "not_supported": "",
                "warnings": [], "usage": {}}
    monkeypatch.setattr(composer, "compose", only_inflation)
    monkeypatch.setattr(explainer, "explain", boom)
    r_inf = client.post("/ai/ask", json={"profile_id": "P00001", "question": "What if inflation is 4%?", "lang": "en"})
    assert r_inf.status_code == 200
    d_inf = r_inf.json()
    assert len(d_inf["comparison"]["plans"]) == 2
    assert d_inf["comparison"]["deltas_vs_baseline"]["ask"]["closing_net_worth_delta"] != 0
    assert d_inf["answer"]["mode"] == "deterministic_fallback"
    assert "synthetic data" in d_inf["disclaimer"].lower()

    # A pure concept question gets the glossary; a what-if about the person never does
    r_concept = client.post("/ai/ask", json={"profile_id": "P00001", "question": "What is inflation?", "lang": "en"})
    assert r_concept.status_code == 200
    assert r_concept.json()["answer"]["mode"] == "concept_glossary"
    assert explainer.explain_concept("Explain what happens to my net worth if I buy a car") is None
    assert explainer.explain_concept("What is the difference between net worth of a master and working now?") is None

    # 15-field Scenario Report export works
    exp = client.get("/export/P00001?decision_id=master").json()
    for field in ("scenario_id", "question", "initial_state", "intervention", "baseline",
                  "time_horizon", "currency", "jurisdiction", "assumptions", "model",
                  "constraints", "outputs", "uncertainty", "validation", "limitations"):
        assert field in exp
    assert "Stefania Stan" in exp["attribution"]


def test_world_and_plan_endpoints_and_early_debt_payoff():
    from fastapi.testclient import TestClient
    from api.main import app

    client = TestClient(app)

    # GET /world works even without data_cache/worlds_b0.npz via built_in_stress_ensemble fallback
    rw = client.get("/world?horizon=60")
    assert rw.status_code == 200
    dw = rw.json()
    assert dw["horizon"] == 60 and dw["n_worlds"] >= 100
    for k in ("prices", "wages", "loan_rate", "unemployment"):
        assert len(dw["series"][k]["central"]) == 60
        assert len(dw["series"][k]["p5"]) == 60
        assert len(dw["series"][k]["p95"]) == 60
    assert "synthetic data" in dw["disclaimer"].lower()

    # POST /plan re-simulates edited actions with zero LLM and exposes full merged series + opening snapshot
    rp = client.post("/plan", json={
        "profile_id": "P00001", "name": "Car loan early payoff", "horizon": 60, "lang": "en",
        "actions": [
            {"kind": "asset", "label": "Car", "amount": 15000, "rate": -0.15, "start": 6},
            {"kind": "loan", "label": "Car loan", "amount": 15000, "rate": 0.05, "term_months": 48, "start": 6, "end": 18},
        ],
    })
    assert rp.status_code == 200
    dp = rp.json()
    assert dp["plan"]["checks"]["n_failed"] == 0
    for col in ("net_worth", "net_worth_real", "assets", "loans", "overdraft", "savings", "shortfall", "dsr"):
        assert col in dp["plan"]["series"]
    assert "opening" in dp["plan"]
    assert dp["plan"]["series"]["loans"][18] == 0.0
    assert dp["plan"]["series"]["loans"][17] > 1000.0
    assert len(dp["described"]) == 2

    # Opening CSV debt early lump-sum payoff via change(target="debts", op="stop")
    st_debt = build_state("P00609", include_history=False)
    assert st_debt.buckets.debts
    tr_base = simulate(st_debt, Plan(id="b", name="b"), horizon=60)
    tr_pay = simulate(st_debt, Plan(id="p", name="p", actions=[
        Action(kind="change", target="debts", op="stop", start=12),
    ]), horizon=60)
    assert tr_pay.checks["n_failed"] == 0
    assert tr_base.months[12].debt > 100.0
    assert tr_pay.months[12].debt == 0.0
    assert tr_pay.kpis["closing_net_worth"] >= tr_base.kpis["closing_net_worth"] - 1.0


def test_unsustainable_plan_cannot_reach_goal_or_win_prob_best():
    from api.main import _default_plans
    from engine.worlds import run_many

    st = build_state("P00001", include_history=False)
    r = run_many(st, _default_plans(), n=30, horizon=120, personal_events=True, seed=0)
    m = r["plans"]["master"]
    assert m["prob_unsustainable"] == 1.0
    assert all(p == 0.0 for p in m["prob_goal"].values())
    assert r["prob_best"]["master"] == 0.0
    assert abs(sum(r["prob_best"].values()) - 1.0) < 1e-9
