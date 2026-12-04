from fastapi.testclient import TestClient

from ai import profile
from api import main

client = TestClient(main.app)
identity = {"name": "Ada", "age": 31, "residence": "Lugano"}


def test_custom_profile_reaches_the_simulation(monkeypatch):
    details = "8000 CHF sul conto, salario netto 50400 annui, affitto 900 al mese, debiti 2500."
    items = [{"kind": kind, "amount": amount, "period": period} for kind, amount, period in (
        ("cash", 8000, "balance"), ("income", 50400, "annual"), ("rent", 900, "monthly"), ("debt", 2500, "balance"))]

    def extract(system, user, schema, name, **kwargs):
        assert user == details
        return {"items": items, "employment": "employed", "clarification": None}, {}

    monkeypatch.setattr(main, "ai_available", lambda: True)
    monkeypatch.setattr(profile, "call_json", extract)
    response = client.post("/profiles/custom", json={**identity, "details": details})
    assert response.status_code == 200, response.text
    prepared = response.json()
    twin = prepared["twin"]
    assert twin["identity"]["display_name"] == "Ada" and not twin["identity"]["synthetic"]
    assert twin["income"][0]["monthly_chf"] == 4200
    assert twin["expenses"][0]["monthly_chf"] == 900
    payload = {"profile_id": "personal", "personal_profile": prepared["profile"], "horizon": 12}
    plans = [{"id": "baseline", "name": "Baseline"}]
    result = client.post("/compare", json={**payload, "plans": plans}).json()
    assert result["plans"][0]["opening"] == {"cash": 8000, "debt": 2500, "assets": 0, "savings": 0}
    assert client.post("/plan", json={**payload, "name": "Scenario", "actions": []}).json()["plan"]["opening"]["cash"] == 8000
    assert client.post("/futures", json={**payload, "n": 10, "plans": plans}).json()["checks_failed"] == 0
    assert client.get("/profiles?q=personal").json()["total"] == 0


def test_blank_profile_and_errors(monkeypatch):
    monkeypatch.setattr(main, "ai_available", lambda: False)
    response = client.post("/profiles/custom", json={**identity, "details": "  "})
    assert response.status_code == 200
    assert response.json()["twin"]["buckets"]["cash"]["value"] == 0
    assert client.post("/profiles/custom", json={**identity, "age": 0}).status_code == 422
    assert client.post("/profiles/custom", json={**identity, "residence": "  "}).status_code == 422
    assert client.post("/compare", json={"profile_id": "personal"}).status_code == 422
    request = {**identity, "details": "Ho uno stipendio lordo di 60000 CHF annui."}
    assert client.post("/profiles/custom", json=request).status_code == 503
    monkeypatch.setattr(main, "ai_available", lambda: True)
    monkeypatch.setattr(profile, "call_json", lambda *a, **kw: ({"items": [], "employment": "employed",
                                                                 "clarification": "Qual è lo stipendio netto?"}, {}))
    assert client.post("/profiles/custom", json=request).json()["detail"] == "Qual è lo stipendio netto?"
    monkeypatch.setattr(profile, "call_json", lambda *a, **kw: ({"items": "invalid"}, {}))
    assert client.post("/profiles/custom", json=request).status_code == 502


def test_goals_are_translated_to_wealth_but_shown_as_written(monkeypatch):
    text = "Vorrei comprare casa entro cinque anni."

    def extract(system, user, schema, name, **kwargs):
        assert user == text and name == "goals"
        draft = {"name": "Comprare casa", "low_chf": 800, "high_chf": 1200, "month": 60}
        return {"goals": [draft, {**draft, "low_chf": 5}], "clarification": None}, {}

    monkeypatch.setattr(main, "ai_available", lambda: True)
    monkeypatch.setattr(profile, "call_json", extract)
    prepared = client.post("/profiles/custom", json={**identity, "goals": text}).json()
    assert [(g["name"], g["target_chf"], g["target_date"]) for g in prepared["twin"]["goals"]] == [("Comprare casa", 1000, "2031-12")]
    payload = {"profile_id": "personal", "personal_profile": prepared["profile"], "plans": [{"id": "baseline", "name": "Baseline"}]}
    compared = client.post("/compare", json=payload).json()
    plan = compared["plans"][0]
    status = plan["goal_status"][0]
    assert status["name"] == "Comprare casa" and status["reached_in_time"] is False
    from ai.explainer import build_facts
    facts, notes = build_facts(compared, lang="it")
    assert any("Comprare casa" in n for n in notes) and "importo" not in str(facts) and "1'000" not in str(facts)
    monkeypatch.setattr(profile, "call_json", lambda *a, **kw: ({"goals": [], "clarification": "Cosa vuoi raggiungere?"}, {}))
    assert client.post("/profiles/custom", json={**identity, "goals": "boh"}).json()["detail"] == "Cosa vuoi raggiungere?"
    monkeypatch.setattr(main, "ai_available", lambda: False)
    assert client.post("/profiles/custom", json={**identity, "goals": text}).status_code == 503


def test_goal_share_grows_with_the_month():
    finances = {"items": [{"kind": "income", "amount": 5000, "period": "monthly"}], "employment": "employed"}
    goal = {"name": "Comprare casa", "target_low_chf": 40000, "target_high_chf": 80000, "target_date": "2031-12"}
    payload = {"profile_id": "personal", "personal_profile": {**identity, "finances": finances, "goals": [goal]},
               "plans": [{"id": "baseline", "name": "Baseline"}], "n": 10}
    plan = client.post("/futures", json=payload).json()["plans"]["baseline"]
    share = plan["prob_goal_by_month"]["Comprare casa"]
    assert len(share) == 120 and share[0] == 0 and share[-1] == 1 and share == sorted(share)
    assert 0 < share[11] < 1  # month 12: 60'000 saved covers half of the 40'000-80'000 range


def test_goal_added_from_the_sidebar(monkeypatch):
    draft = {"name": "Buy a home", "low_chf": 80000, "high_chf": 150000, "month": 60}
    monkeypatch.setattr(main, "ai_available", lambda: True)
    monkeypatch.setattr(profile, "call_json", lambda *a, **kw: ({"goals": [draft], "clarification": None}, {}))
    goal = client.post("/goals", json={"text": "buy a home"}).json()["goals"][0]
    assert goal["name"] == "Buy a home" and goal["target_low_chf"] == 80000 and goal["provenance"] == "assumption"
    pid = client.get("/profiles?limit=1").json()["items"][0]["profile_id"]
    plan = {"id": "baseline", "name": "Baseline", "goals": [goal]}
    status = client.post("/compare", json={"profile_id": pid, "plans": [plan]}).json()["plans"][0]["goal_status"]
    assert status[-1]["name"] == "Buy a home"
    monkeypatch.setattr(profile, "call_json", lambda *a, **kw: ({"goals": [], "clarification": "What do you want?"}, {}))
    assert client.post("/goals", json={"text": "hmm ok"}).json()["detail"] == "What do you want?"
