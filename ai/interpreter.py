"""Interprete: una domanda in linguaggio naturale diventa un piano e delle ipotesi per il motore.

Il modello sceglie SOLO tra decisioni e ipotesi che esistono; il codice valida e limita i valori
all'intervallo del registro. Se la domanda non e rappresentabile, lo dice invece di inventare.
"""
from __future__ import annotations

from contracts.models import Plan, PlannedDecision
from engine.registry import assumptions_registry, decision_catalog
from .llm import call_json

SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["plan_name", "decisions", "assumptions", "understood_as", "not_supported"],
    "properties": {
        "plan_name": {"type": "string"},
        "decisions": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["decision_id", "start_month"],
            "properties": {"decision_id": {"type": "string"}, "start_month": {"type": "integer"}}}},
        "assumptions": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["key", "value"],
            "properties": {"key": {"type": "string"}, "value": {"type": "number"}}}},
        "understood_as": {"type": "string"},
        "not_supported": {"type": "string"},
    },
}


def _system(start_month: str) -> str:
    decs = "\n".join(f"- {d.id}: {d.name}. {d.description}" for d in decision_catalog().values())
    ass = "\n".join(
        f"- {a.key} = {a.value:g} [{a.min:g}..{a.max:g}] ({a.unit}) {a.note}"
        for a in assumptions_registry().values() if a.min is not None and a.min != a.max)
    return f"""Traduci la domanda di una persona in una richiesta per un simulatore finanziario.
Non fai calcoli e non dai consigli: scegli solo quali decisioni e ipotesi usare.

La simulazione parte da {start_month} (mese 0) ed e mensile. "Tra un anno" = start_month 12.

DECISIONI DISPONIBILI (usa solo questi id):
{decs}

IPOTESI MODIFICABILI (chiave = valore attuale [min..max] (unita) nota):
{ass}

Regole:
- decisions: le scelte che la persona vuole provare, con il mese d'inizio. Lista vuota se chiede solo
  di continuare come oggi o di cambiare un'ipotesi.
- assumptions: solo le ipotesi che la domanda cambia in modo esplicito, nel valore e nell'unita del
  registro (percentuali come frazione: 3% = 0.03). Non aggiungere ipotesi non richieste.
- Per cambiare lo stipendio senza master usa master_premium (quota in meno rispetto al master).
- understood_as: una frase, nella stessa lingua della domanda, che dice come hai interpretato la domanda, senza numeri calcolati.
- not_supported: stringa vuota se tutto e rappresentabile; altrimenti spiega in una frase (nella lingua della domanda) quale parte
  della domanda il simulatore non sa rappresentare (non inventare decisioni o chiavi).
- plan_name: nome breve del piano, nella lingua della domanda."""


def interpret(question: str, start_month: str = "2027-01", model: str | None = None, lang: str = "it") -> dict:
    language = "ENGLISH" if lang == "en" else "ITALIANO"
    user = f"LINGUA OBBLIGATORIA per understood_as, not_supported e plan_name: {language}\n\nDOMANDA: {question}"
    raw, usage = call_json(_system(start_month), user, SCHEMA, "richiesta", model=model)
    reg, cat = assumptions_registry(), decision_catalog()
    warnings: list[str] = []
    decisions = []
    for d in raw["decisions"]:
        if d["decision_id"] not in cat:
            warnings.append(f"Decisione sconosciuta ignorata: {d['decision_id']}")
            continue
        decisions.append(PlannedDecision(decision_id=d["decision_id"], start_month=min(max(int(d["start_month"]), 0), 119)))
    assumptions: dict[str, float] = {}
    for a in raw["assumptions"]:
        k, v = a["key"], float(a["value"])
        if k not in reg:
            warnings.append(f"Ipotesi sconosciuta ignorata: {k}")
            continue
        lo, hi = reg[k].min, reg[k].max
        if lo is not None and hi is not None and not lo <= v <= hi:
            clamped = min(max(v, lo), hi)
            warnings.append(f"{k}: {v:g} fuori dall'intervallo [{lo:g}..{hi:g}], usato {clamped:g}")
            v = clamped
        assumptions[k] = v
    plan = Plan(id="ask", name=raw["plan_name"][:60] or "Piano richiesto", decisions=decisions)
    return {"plan": plan, "assumptions": assumptions, "understood_as": raw["understood_as"],
            "not_supported": raw["not_supported"], "warnings": warnings, "usage": usage}
