"""Riconciliazione: i nostri totali mensili devono coincidere con synthetic-cash-balances.csv.

Controlli, per ogni profilo:
  R1  somma delle transazioni del mese = net_transactions_chf
  R2  apertura + netto = chiusura
  R3  apertura del mese = chiusura del mese precedente
  R4  apertura del primo mese = saldo iniziale di conto, profilo e attivita (cash)
  R5  lo stato "negative_balance_requires_financing" coincide con chiusura < 0
"""
from __future__ import annotations

import pandas as pd

from .config import TOL
from .ingest import load_monthly
from .sources import cash_balances, profiles, table


def reconcile_all() -> pd.DataFrame:
    """Una riga per profilo, con l'esito di ogni controllo e lo scarto massimo."""
    net = (
        load_monthly().groupby(["profile_id", "month"], as_index=False)["amount_chf"].sum()
        .rename(columns={"amount_chf": "our_net"})
    )
    cb = cash_balances().merge(net, on=["profile_id", "month"], how="left")
    cb["our_net"] = cb["our_net"].fillna(0.0)
    cb = cb.sort_values(["profile_id", "month"])
    cb["d1"] = (cb["our_net"] - cb["net_transactions_chf"]).abs()
    cb["d2"] = (cb["opening_cash_chf"] + cb["net_transactions_chf"] - cb["closing_cash_chf"]).abs()
    prev = cb.groupby("profile_id")["closing_cash_chf"].shift(1)
    cb["d3"] = (cb["opening_cash_chf"] - prev).abs().fillna(0.0)
    cb["r5"] = (cb["closing_cash_chf"] < 0) == (cb["status"] == "negative_balance_requires_financing")

    first = cb.groupby("profile_id").first()["opening_cash_chf"]
    acc = table("synthetic-accounts").set_index("profile_id")["opening_balance_chf"]
    prof = profiles().set_index("profile_id")["opening_cash_chf"]
    assets = table("synthetic-assets")
    cash_asset = assets[assets["asset_type"] == "cash"].set_index("profile_id")["value_chf"]
    d4 = pd.concat([(first - acc).abs(), (first - prof).abs(), (first - cash_asset).abs()], axis=1).max(axis=1)

    g = cb.groupby("profile_id")
    out = pd.DataFrame({
        "months": g.size(),
        "R1_max_diff": g["d1"].max(),
        "R2_max_diff": g["d2"].max(),
        "R3_max_diff": g["d3"].max(),
        "R4_max_diff": d4,
        "R5_ok": g["r5"].all(),
    })
    out["max_abs_diff"] = out[["R1_max_diff", "R2_max_diff", "R3_max_diff", "R4_max_diff"]].max(axis=1)
    out["reconciled"] = (out["max_abs_diff"] <= TOL) & out["R5_ok"] & (out["months"] == 24)
    return out.reset_index()


def summary(df: pd.DataFrame) -> dict:
    return {
        "profiles": int(len(df)),
        "reconciled": int(df["reconciled"].sum()),
        "failed": df.loc[~df["reconciled"], "profile_id"].tolist(),
        "profile_months_checked": int(df["months"].sum()),
        "max_abs_diff_chf": float(df["max_abs_diff"].max()),
        "tolerance_chf": TOL,
    }
