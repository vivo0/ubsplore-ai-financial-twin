"""Limits a person writes in their own words, and the exact split of why two paths end apart."""
import pytest
from fastapi.testclient import TestClient

from ai import composer, limits as limits_ai
from api import main
from contracts.models import Action, Constraint, Plan
from engine import constraints as C
from engine.attribution import attribute, attribution_summary
from engine.simulate import simulate
from engine.worlds import run_many
from twin.build_state import build_state

client = TestClient(main.app)
CAR = Plan(id="car", name="car", actions=[
    Action(kind="loan", label="Car loan", amount=20000, rate=0.05, term_months=48, start=3),
    Action(kind="asset", label="Car", amount=20000, rate=-0.15, start=3),
    Action(kind="job", label="Job", gross_annual=85000, start=0, replaces=["salary_or_support"])])


@pytest.fixture(scope="module")
def alexia():
    return build_state("P00001")


@pytest.mark.parametrize("measure", ["net_worth", "liquid_wealth"])
def test_the_gap_between_two_paths_is_fully_explained(alexia, measure):
    base, alt = simulate(alexia, Plan(id="b", name="b")), simulate(alexia, CAR)
    for until in (None, 30):
        a = attribute(base, alt, until_month=until, measure=measure)
        assert abs(a["residual"]) < 2.0                      # only cent rounding of the stored monthly ledger
        assert abs(a["total_delta"]) > 1000 and a["by_group"]
    assert attribution_summary(base, alt)["net_worth"]["total_delta"] == attribute(base, alt)["total_delta"]


def test_attribution_endpoint_follows_the_month_and_the_branch_assumptions():
    body = {"profile_id": "P00001", "baseline": {"id": "b", "name": "b"}, "plan": CAR.model_dump()}
    end = client.post("/attribution", json=body).json()["net_worth"]
    early = client.post("/attribution", json={**body, "until_month": 12}).json()["net_worth"]
    assert early["until_month"] == 12 and early["total_delta"] != end["total_delta"]
    assert {g["group"] for g in end["by_group"]} >= {"income", "taxes", "interest"}
    hot = {**CAR.model_dump(), "overrides": {"inflation_annual": 0.05}}
    assert client.post("/attribution", json={**body, "plan": hot}).json()["net_worth"]["total_delta"] != end["total_delta"]


def test_a_limit_is_checked_month_by_month_and_never_changes_the_path(alexia):
    free = simulate(alexia, CAR)
    limited = CAR.model_copy(update={"constraints": [
        Constraint(id="a", kind="no_new_credit", threshold=0, label="No new debts"),
        Constraint(id="b", kind="min_liquidity", threshold=-1e7, label="Never below"),
    ]})
    tr = simulate(alexia, limited)
    assert [m.net_worth for m in tr.months] == [m.net_worth for m in free.months]
    debts, floor = C.evaluate(tr, limited.constraints)
    assert not debts.met and debts.first_breach_month == tr.months[3].month and floor.met
    out = run_many(alexia, [limited, Plan(id="b", name="b")], n=12)
    rows = out["plans"]["car"]["constraints"]
    assert [r["label"] for r in rows] == ["No new debts", "Never below"] and rows[0]["prob_met"] == 0.0 and rows[1]["prob_met"] == 1.0
    assert "constraints" not in out["plans"]["b"]
    packed = client.post("/compare", json={"profile_id": "P00001", "plans": [limited.model_dump()]}).json()["plans"][0]
    assert [c["met"] for c in packed["constraints"]] == [False, True]


def test_limits_come_from_the_persons_words_never_from_a_list(monkeypatch):
    seen = {}

    def fake(system, user, schema, name, **kw):
        seen["system"], seen["user"] = system, user
        return {"limits": [{"name": "Mai sotto 5'000", "kind": "min_liquidity", "threshold": 5000},
                           {"name": "Senza senso", "kind": "max_dsr", "threshold": 40}], "clarification": None}, {}

    monkeypatch.setattr(limits_ai, "call_json", fake)
    monkeypatch.setattr(main, "ai_available", lambda: True)
    got = client.post("/limits", json={"text": "non voglio mai scendere sotto 5000 franchi", "lang": "it"}).json()["limits"]
    assert len(got) == 1 and got[0]["label"] == "Mai sotto 5'000" and got[0]["threshold"] == 5000 and got[0]["source"] == "user"
    assert "non voglio mai scendere" in seen["user"] and "Italiano" in seen["system"]
    monkeypatch.setattr(limits_ai, "call_json", lambda *a, **k: ({"limits": [], "clarification": "Quale importo?"}, {}))
    r = client.post("/limits", json={"text": "voglio stare tranquillo", "lang": "it"})
    assert r.status_code == 422 and r.json()["detail"] == "Quale importo?"


def test_a_limit_written_in_the_chat_rides_on_the_branch(monkeypatch):
    raw = {"plan_name": "Prudente", "understood_as": "u", "city": "", "actions": [], "end_previous": [], "assumptions": [],
           "not_supported": "", "goals": [], "limits": [{"name": "No new debts", "kind": "no_new_credit", "threshold": 0}]}
    monkeypatch.setattr(composer, "call_json", lambda *a, **k: (raw, {}))
    monkeypatch.setattr(main, "ai_available", lambda: True)
    body = {"profile_id": "P00001", "question": "I never want new debts", "explain": False}
    out = client.post("/ai/ask", json=body).json()
    assert out["limits"] == ["No new debts"] and out["plan"]["constraints"][0]["kind"] == "no_new_credit"
    assert out["comparison"]["plans"][-1]["constraints"][0]["label"] == "No new debts"
    again = client.post("/ai/ask", json={**body, "base_limits": out["plan"]["constraints"]}).json()
    assert again["limits"] == [] and again["plan"] is None           # already on the branch: nothing new to add
