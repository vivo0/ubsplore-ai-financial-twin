"""Live onboarding evaluation with fictional inputs. Each case calls OpenRouter.

Run explicitly: .venv/bin/python -m pytest -q tests/eval/profile_eval.py
"""
import re

import pytest
from fastapi.testclient import TestClient

from api.main import app


IDENTITY = {"name": "Léa Test", "age": 29, "residence": "Bellinzona"}
client = TestClient(app)


@pytest.mark.parametrize(("text", "expected", "employment"), [
    pytest.param(
        "Sono dipendente a tempo pieno. Ho 8’000 CHF sul conto e 2’500 CHF di debiti. "
        "Stipendio netto 4’200 CHF al mese, affitto 950 CHF mensili.",
        dict(cash=8000, debt=2500, income=4200, rent=950), "employed", id="monthly"),
    pytest.param(
        "Stipendio netto annuo CHF 63'600. Pago CHF 1'050 di affitto mensile e "
        "CHF 3'000 all'anno di assicurazione. Sul conto ci sono CHF 1'234.50.",
        dict(cash=1234.50, income=5300, rent=1050, other=250), None, id="annual-and-decimals"),
    pytest.param(
        "Sono studentessa. Spendo 1’800 CHF al mese in tutto, inclusi 1’100 di affitto "
        "e 300 di alimentari. I miei mi versano 700 CHF ogni mese.",
        dict(income=700, rent=1100, other=700), "student", id="inclusive-expenses"),
    pytest.param(
        "Ho CHF 25'000 di patrimonio netto. Di questi, CHF 12'000 sono investiti in ETF. "
        "Ho CHF 4'000 nel terzo pilastro e un debito residuo di CHF 3'000.",
        dict(cash=12000, investments=12000, pension=4000, debt=3000), None, id="net-worth"),
    pytest.param(
        "Sul conto ho 7’000 CHF, anzi correggo: il saldo effettivo è 6’400 CHF. "
        "Prendo 3’800 CHF netti al mese. L'anno prossimo vorrei guadagnarne 5’000 e comprare un'auto da 20’000.",
        dict(cash=6400, income=3800), None, id="correction-and-future"),
    pytest.param(
        "Sono disoccupato e parto da zero. Non ho entrate, risparmi, spese o debiti.",
        {}, "unemployed", id="explicit-zero"),
    pytest.param(
        "L'affitto dell'appartamento è 2’400 CHF al mese. Io pago 900 CHF e il mio coinquilino "
        "paga il resto. Il suo stipendio è 4’000 CHF netti al mese. Il mio è 3’200 CHF netti al mese.",
        dict(rent=900, income=3200), None, id="shared-household"),
    pytest.param(
        "Lavoro part-time. Ricevo CHF 3’000 netti per 13 mensilità. Il netto annuo totale "
        "incluse tutte le mensilità è CHF 39’000.",
        dict(income=3250), "part_time", id="thirteenth-with-annual-total"),
])
def test_live_profile_values(text, expected, employment):
    response = client.post("/profiles/custom", json={**IDENTITY, "details": text})
    assert response.status_code == 200, response.text
    twin = response.json()["twin"]
    identity = twin["identity"]
    assert (identity["display_name"], identity["age"], identity["city"]) == tuple(
        IDENTITY[k] for k in ("name", "age", "residence"))
    if employment:
        assert identity["employment_status"] == employment
    buckets = twin["buckets"]
    observed = {key: buckets[key]["value"] for key in ("cash", "investments", "pension")}
    observed["debt"] = sum(d["principal_chf"] for d in buckets["debts"])
    observed["income"] = twin["diagnostics"]["avg_monthly_income_chf"]
    for key, category in (("rent", "housing_rent"), ("other", "other_expenses")):
        observed[key] = sum(row["monthly_chf"] for row in twin["expenses"] if row["category"] == category)
    assert observed == {key: expected.get(key, 0) for key in observed}
    assert twin["diagnostics"]["avg_monthly_expenses_chf"] == expected.get("rent", 0) + expected.get("other", 0)


@pytest.mark.parametrize(("text", "reason"), [
    pytest.param("Guadagno 78’000 CHF lordi ogni anno.", r"nett", id="gross-income"),
    pytest.param("Ho 2’000 euro sul conto e pago 700 CHF di affitto mensile.", r"chf|franch", id="eur"),
    pytest.param("Ho un debito residuo di 12’000 CHF con rata mensile di 340 CHF e interesse del 5%.",
                 r"rat[ae]|interess|tasso", id="loan-terms"),
    pytest.param("Oggi il cielo è azzurro.", r"finanz|patrimon|reddit|entrate|risparmi", id="unrelated"),
    pytest.param("Sul conto ho 8’000 CHF, nessun altro attivo né debito. Il mio patrimonio netto è 30’000 CHF.",
                 r"patrimonio|saldi|incoeren|coincid|coeren", id="inconsistent-wealth"),
    pytest.param("Guadagno tra 3’000 e 5’000 CHF netti al mese, non so indicare una media.",
                 r"medi|precis|importo|cifra|variab|intervallo", id="uncertain-income"),
])
def test_live_profile_clarification(text, reason):
    response = client.post("/profiles/custom", json={**IDENTITY, "details": text})
    assert response.status_code == 422, response.text
    assert re.search(reason, response.json()["detail"], re.IGNORECASE), response.text


@pytest.mark.parametrize(("text", "monthly", "reason"), [
    pytest.param("Ricevo 3’000 CHF netti per ciascuna delle 13 mensilità, tredicesima compresa.",
                 3250, r"annu|tredicesima|mensilit|13", id="thirteenth-without-annual-total"),
    pytest.param("Ricevo un sostegno di 150 CHF ogni settimana, per tutte le 52 settimane dell'anno.",
                 650, r"settim|annu|mensil|mese", id="weekly-support"),
])
def test_live_income_frequency(text, monthly, reason):
    # A precise clarification is acceptable when the source period cannot be represented.
    response = client.post("/profiles/custom", json={**IDENTITY, "details": text})
    if response.status_code == 422:
        assert re.search(reason, response.json()["detail"], re.IGNORECASE), response.text
        return
    assert response.status_code == 200, response.text
    assert response.json()["twin"]["diagnostics"]["avg_monthly_income_chf"] == pytest.approx(monthly)
