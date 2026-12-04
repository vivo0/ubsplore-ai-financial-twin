"""Test senza rete: il modello e sostituito da risposte finte. Verificano i controlli del nostro codice."""
import pytest

from ai import explainer, interpreter
from ai.llm import LLMError


def fake(answers):
    it = iter(answers)
    return lambda *a, **k: (next(it), {})


def test_interpreter_drops_unknown_and_clamps(monkeypatch):  # vecchio interprete a menu: resta come riserva
    monkeypatch.setattr(interpreter, "call_json", fake([{
        "plan_name": "x", "understood_as": "u", "not_supported": "",
        "decisions": [{"decision_id": "master", "start_month": 500}, {"decision_id": "inventata", "start_month": 0}],
        "assumptions": [{"key": "tuition_semester", "value": 99999}, {"key": "non_esiste", "value": 1}]}]))
    r = interpreter.interpret("q")
    assert [(d.decision_id, d.start_month) for d in r["plan"].decisions] == [("master", 119)]
    assert r["assumptions"] == {"tuition_semester": 780.0} and len(r["warnings"]) == 3


FACTS = [{"id": "F1", "label": "patrimonio", "value": "100 CHF"}]


def test_explainer_substitutes_engine_numbers(monkeypatch):
    monkeypatch.setattr(explainer, "call_json", fake([{"text": "Il patrimonio finale e {{F1}}."}]))
    r = explainer.explain("q", FACTS)
    assert r["text"] == "Il patrimonio finale e 100 CHF." and r["facts_used"] == ["F1"]


def test_explainer_rejects_model_written_numbers(monkeypatch):
    monkeypatch.setattr(explainer, "call_json", fake([{"text": "Circa 120 CHF."}, {"text": "Vale {{F9}}."}]))
    with pytest.raises(LLMError):
        explainer.explain("q", FACTS)
    monkeypatch.setattr(explainer, "call_json", fake([{"text": "Circa 120 CHF."}, {"text": "Vale {{F1}}."}]))
    assert explainer.explain("q", FACTS)["attempts"] == 2


def test_facts_come_from_the_engine():
    from fastapi.testclient import TestClient
    from api.main import app
    cmp_ = TestClient(app).post("/compare", json={"profile_id": "P00001"}).json()
    facts, notes = explainer.build_facts(cmp_)
    assert any(f["value"] == "-159'492 CHF" for f in facts)
    assert any("NON e sostenibile" in n for n in notes) and len({f["id"] for f in facts}) == len(facts)


# --------------------------------------------------------------------------- #
# Compositore: il modello scrive azioni, il codice le controlla
# --------------------------------------------------------------------------- #
from ai import composer  # noqa: E402
from engine.registry import example_actions  # noqa: E402
from twin.build_state import build_state  # noqa: E402


def act(**kw):
    base = {"kind": "flow", "label": "", "start_month": 0, "end_month": None, "condition": "always", "amount": None,
            "currency": "CHF", "direction": "out", "cadence": "monthly", "months_of_year": [], "index": "prices",
            "category": "", "essential": False, "target": "", "op": "none", "factor": None, "gross_annual": None,
            "share": 1, "growth_real": None, "tax_region": "CH-VD", "replaces_current_income": False, "rate": None,
            "term_months": None, "refs": [], "number_source": "none"}
    return {**base, **kw}


def reply(actions, **kw):
    return {"plan_name": "x", "understood_as": "u", "not_supported": "", "actions": actions, "end_previous": [],
            "assumptions": [], **kw}


def test_composer_validates_what_the_model_writes(monkeypatch):
    state = build_state("P00001")
    monkeypatch.setattr(composer, "call_json", fake([reply([
        act(kind="asset", label="Car", amount=12000, rate=-0.9, start_month=12, number_source="user"),
        act(kind="flow", label="Running costs", amount=250, start_month=12, category="car", number_source="estimate"),
        act(kind="flow", label="No amount"),
        act(kind="change", label="Ghost", target="does_not_exist", op="stop"),
        act(kind="job", label="Job", refs=[{"field": "gross_annual", "key": "salary_entry_gross"}, {"field": "amount", "key": "invented"}],
            replaces_current_income=True, number_source="registry"),
    ], assumptions=[{"key": "inflation_annual", "value": 0.5}])]))
    r = composer.compose("q", state, "2027-01")
    kinds = [(a.kind, a.label) for a in r["new_actions"]]
    assert kinds == [("asset", "Car"), ("flow", "Running costs"), ("job", "Job")]
    car, costs, job = r["new_actions"]
    assert car.rate == -0.5 and car.sources == {"amount": "user"} and costs.sources == {"amount": "estimate"}
    assert job.refs == {"gross_annual": "@salary_entry_gross"} and job.replaces == ["salary_or_support"]
    assert r["assumptions"] == {"inflation_annual": 0.06} and len(r["warnings"]) == 5


def test_composer_branches_from_an_existing_plan(monkeypatch):
    state = build_state("P00001")
    base = example_actions("master")                        # 0 stop education, 1 tuition, 2 material, 3 job after, 4 work costs
    monkeypatch.setattr(composer, "call_json", fake([reply(
        [act(kind="job", label="Job now", gross_annual=65000, start_month=12, replaces_current_income=True, number_source="user")],
        end_previous=[1, 2, 3, 4])]))
    r = composer.compose("I drop out and work", state, "2027-01", at_month=12, base=base)
    acts = r["plan"].actions
    assert [a.kind for a in acts] == ["change", "flow", "flow", "job"]          # il lavoro dopo il master non accade piu
    assert acts[1].end == 12 and acts[2].end == 12 and acts[3].gross_annual == 65000
    from engine.simulate import simulate
    from contracts.models import Plan
    tr = simulate(state, r["plan"])
    before = simulate(state, Plan(id="b", name="b", actions=base))
    assert tr.checks["n_failed"] == 0
    assert [m.net_worth for m in tr.months[:12]] == [m.net_worth for m in before.months[:12]]   # stesso passato
    assert tr.months[13].net_worth != before.months[13].net_worth                               # futuro diverso


def test_a_wish_becomes_a_goal_on_the_branch(monkeypatch):
    from fastapi.testclient import TestClient
    from api import main
    raw = {"plan_name": "Business", "understood_as": "You want to start a business.", "actions": [], "end_previous": [],
           "assumptions": [], "not_supported": "",
           "goals": [{"name": "Start a business", "low_chf": 30000, "high_chf": 90000, "month": 60}] * 2}
    monkeypatch.setattr(main, "ai_available", lambda: True)
    monkeypatch.setattr(composer, "call_json", lambda *a, **k: (raw, {}))
    client = TestClient(main.app)
    pid = client.get("/profiles?limit=1").json()["items"][0]["profile_id"]
    out = client.post("/ai/ask", json={"profile_id": pid, "question": "I want to start a business", "explain": False}).json()
    assert out["goals"] == ["Start a business"] and len(out["plan"]["goals"]) == 1
    status = out["comparison"]["plans"][-1]["goal_status"]
    assert status[-1]["name"] == "Start a business" and len(status[-1]["first_reached_steps"]) == 5
    futures = client.post("/futures", json={"profile_id": pid, "n": 10, "plans": [out["plan"]]}).json()
    assert len(futures["plans"]["ask"]["prob_goal_by_month"]["Start a business"]) == 120
