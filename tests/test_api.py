from fastapi.testclient import TestClient

from api.main import app

c = TestClient(app)


def test_health_twin_registry():
    assert c.get("/health").json()["profiles"] == 1200
    t = c.get("/twin/P00001").json()
    assert t["buckets"]["cash"]["value"] == -16741.11 and len(t["history"]) == 24
    assert c.get("/twin/NOPE").status_code == 404
    assert any(a["key"] == "master_premium" for a in c.get("/assumptions").json())
    assert {d["id"] for d in c.get("/decisions").json()} >= {"work_now", "master", "abroad", "master_parttime", "frugal"}
    assert c.get("/profiles?q=Lausanne&limit=5").json()["total"] > 0


def test_simulate_and_errors():
    body = {"profile_id": "P00001", "plan": {"id": "m", "name": "m", "decisions": [{"decision_id": "master"}]}}
    tr = c.post("/simulate", json=body).json()
    assert len(tr["months"]) == 120 and tr["checks"]["n_failed"] == 0
    assert c.post("/simulate", json={**body, "assumptions": {"inventata": 1}}).status_code == 422
    bad = {"profile_id": "P00001", "plan": {"id": "x", "name": "x", "decisions": [{"decision_id": "nope"}]}}
    assert c.post("/simulate", json=bad).status_code == 422
    assert c.post("/simulate", json={**body, "world": 3, "personal_events": True}).json()["world_id"] == "b0-0003"


def test_compare_futures_breakeven():
    r = c.post("/compare", json={"profile_id": "P00001"}).json()
    assert [p["plan_id"] for p in r["plans"]] == ["baseline", "work_now", "master", "abroad", "master_parttime"]
    assert len(r["plans"][0]["series"]["net_worth"]) == 120
    f = c.post("/futures", json={"profile_id": "P00001", "n": 20}).json()
    assert f["checks_failed"] == 0 and len(f["plans"]["master"]["fan"]["p50"]) == 120
    b = c.get("/breakeven/P00001").json()
    assert 0.1 < b["breakeven_premium"] < 0.3


def test_analysis_endpoints():
    s = c.post("/sensitivity", json={"profile_id": "P00001"}).json()
    assert s["items"][0]["key"] == "master_premium" and s["items"][0]["flips_sign"]
    r = c.post("/solve", json={"decisions": ["abroad"], "key": "abroad_salary_gross_eur", "goal_name": "Emergency savings"}).json()
    assert r["status"] == "solved" and 34000 < r["value"] < 52000
    assert c.post("/solve", json={"key": "frugal_factor"}).status_code == 422
    rp = c.get("/replay/P00001").json()
    assert rp["actual_end_balance"] == -16741.11 and len(rp["steps"]) == 18
    v = c.get("/validation").json()
    assert v["reconciliation"]["failed"] == [] and v["backtest"]["median_error_as_share_of_spending"] < 0.10
    assert v["backtest"]["median_abs_error_chf"] < v["backtest"]["naive_median_abs_error_chf"] / 5


def test_parttime_master_is_a_sustainable_middle_way():
    r = c.post("/compare", json={"profile_id": "P00001"}).json()
    p = {x["plan_id"]: x for x in r["plans"]}
    assert p["master_parttime"]["sustainable"] and not p["master"]["sustainable"]
    assert p["master_parttime"]["kpis"]["max_debt"] < p["master"]["kpis"]["max_debt"]
