"""Registro delle ipotesi, tabella fiscale indicativa e catalogo delle decisioni."""
from __future__ import annotations

import csv
import json
from functools import lru_cache
from pathlib import Path

from contracts.models import Action, Assumption, Decision

DATA = Path(__file__).resolve().parent.parent / "params"


@lru_cache(maxsize=1)
def assumptions_registry() -> dict[str, Assumption]:
    out = {}
    with open(DATA / "assumptions.csv", newline="") as f:
        for r in csv.DictReader(f):
            out[r["key"]] = Assumption(
                key=r["key"], value=float(r["value"]),
                min=float(r["min"]) if r["min"] else None, max=float(r["max"]) if r["max"] else None,
                unit=r["unit"], source_type=r["source_type"], source=r["source"], note=r["note"],
            )
    return out


def default_assumptions() -> dict[str, float]:
    return {k: a.value for k, a in assumptions_registry().items()}


@lru_cache(maxsize=1)
def tax_table() -> dict[str, list[tuple[float, float]]]:
    out: dict[str, list[tuple[float, float]]] = {}
    with open(DATA / "tax_effective.csv", newline="") as f:
        for r in csv.DictReader(f):
            out.setdefault(r["region"], []).append((float(r["gross_annual"]), float(r["effective_rate"])))
    return {k: sorted(v) for k, v in out.items()}


def effective_tax_rate(region: str, gross_annual_real: float) -> float:
    """Interpolazione lineare sulla tabella indicativa; oltre l'ultimo punto resta costante."""
    pts = tax_table()[region]
    if gross_annual_real <= pts[0][0]:
        return pts[0][1]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if gross_annual_real <= x1:
            return y0 + (y1 - y0) * (gross_annual_real - x0) / (x1 - x0)
    return pts[-1][1]


@lru_cache(maxsize=1)
def decision_catalog() -> dict[str, Decision]:
    raw = json.loads((DATA / "decisions" / "catalog.json").read_text())
    return {d["id"]: Decision(**d) for d in raw}


@lru_cache(maxsize=1)
def examples() -> dict[str, dict]:
    """Piani d'esempio scritti nel linguaggio del motore (azioni). Non sono casi speciali: sono dati."""
    raw = json.loads((DATA / "examples.json").read_text())
    return {d["id"]: {**d, "actions": [Action(**a) for a in d["actions"]]} for d in raw}


def example_actions(example_id: str, at_month: int = 0) -> list[Action]:
    return [a.model_copy(update={"offset": at_month}) for a in examples()[example_id]["actions"]]
