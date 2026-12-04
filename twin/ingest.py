"""Legge il CSV delle transazioni (65 MB dentro lo zip) una volta sola e salva due tabelle veloci."""
from __future__ import annotations

import zipfile

import pandas as pd

from .config import CACHE, DATA, KNOWN

MONTHLY = CACHE / "tx_monthly.parquet"
EVENTS = CACHE / "tx_events.parquet"
EVENT_CATEGORIES = ["unexpected_expense", "annual_bonus", "travel", "education"]


def read_transactions() -> pd.DataFrame:
    with zipfile.ZipFile(DATA / "synthetic-transactions.zip") as z:
        with z.open("synthetic-transactions.csv") as f:
            df = pd.read_csv(f, parse_dates=["date"])
    unknown = set(df["category"].unique()) - KNOWN
    if unknown:
        raise ValueError(f"Categorie non classificate: {sorted(unknown)}")
    if set(df["currency"].unique()) != {"CHF"}:
        raise ValueError("Attesa una sola valuta (CHF)")
    bad_sign = ((df["transaction_type"] == "expense") & (df["amount_chf"] > 0)) | (
        (df["transaction_type"] == "income") & (df["amount_chf"] < 0)
    )
    if bad_sign.any():
        raise ValueError(f"{int(bad_sign.sum())} transazioni con segno incoerente")
    df["month"] = df["date"].dt.strftime("%Y-%m")
    return df


def ingest(force: bool = False) -> None:
    if MONTHLY.exists() and EVENTS.exists() and not force:
        return
    CACHE.mkdir(exist_ok=True)
    df = read_transactions()
    monthly = (
        df.groupby(["profile_id", "month", "transaction_type", "category"], as_index=False)
        .agg(amount_chf=("amount_chf", "sum"), n=("amount_chf", "size"))
    )
    monthly["amount_chf"] = monthly["amount_chf"].round(2)
    monthly.to_parquet(MONTHLY, index=False)
    ev = df[df["category"].isin(EVENT_CATEGORIES)][
        ["profile_id", "date", "month", "category", "amount_chf"]
    ].copy()
    ev["date"] = ev["date"].dt.strftime("%Y-%m-%d")
    ev.to_parquet(EVENTS, index=False)


def load_monthly() -> pd.DataFrame:
    ingest()
    return pd.read_parquet(MONTHLY)


def load_events() -> pd.DataFrame:
    ingest()
    return pd.read_parquet(EVENTS)
