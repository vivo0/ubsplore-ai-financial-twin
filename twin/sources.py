"""Carica i file piccoli (profili, saldi, conti, attivita, debiti, obiettivi, eventi)."""
from __future__ import annotations

from functools import lru_cache

import pandas as pd

from .config import DATA


@lru_cache(maxsize=None)
def table(name: str) -> pd.DataFrame:
    return pd.read_csv(DATA / f"{name}.csv")


def profiles() -> pd.DataFrame:
    return table("synthetic-profiles")


def cash_balances() -> pd.DataFrame:
    return table("synthetic-cash-balances")
