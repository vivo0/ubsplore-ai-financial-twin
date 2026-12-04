"""Uso:
  python -m twin ingest [--force]      prepara le tabelle veloci dalle transazioni
  python -m twin reconcile             controlla tutti i profili contro i saldi mensili
  python -m twin build P00001 [-o f]   stato del gemello in JSON
  python -m twin show P00001           riassunto leggibile
  python -m twin list                  elenco dei profili
"""
from __future__ import annotations

import argparse
import json
import sys

from .build_state import build_state
from .ingest import ingest
from .reconcile import reconcile_all, summary
from .sources import profiles


def show(pid: str) -> None:
    s = build_state(pid)
    i, d, b = s.identity, s.diagnostics, s.buckets
    print(f"{i.display_name} ({i.profile_id}) - {i.age} anni, {i.city} ({i.canton}), {i.employment_status}, {i.household_type}")
    print(f"Stato al {s.as_of}  |  riconciliato con i saldi: {'si' if d.reconciled else 'NO'}")
    print(f"\nLiquidita {b.cash.value:>12,.2f} CHF   Investimenti {b.investments.value:>12,.2f}   Debiti {sum(x.principal_chf for x in b.debts):>12,.2f}")
    print("\nEntrate (ritmo mensile)")
    for x in s.income:
        print(f"  {x.category:<20}{x.monthly_chf:>10,.2f}  {x.kind}")
    print("Spese (ritmo mensile)")
    for x in s.expenses:
        tag = "essenziale" if x.essential else "non essenziale"
        extra = f"  {x.amount_per_occurrence_chf:,.0f} x {x.occurrences_per_year}/anno" if x.amount_per_occurrence_chf else ""
        print(f"  {x.category:<20}{x.monthly_chf:>10,.2f}  {x.kind:<10} {tag}{extra}")
    u = s.unexpected
    print(f"Imprevisti: {u.n_events} in {u.months_observed} mesi osservati; il motore usa prob. mensile {u.monthly_probability:.1%} e media {u.mean_chf:,.0f} CHF"
          f" (peso del dato personale: frequenza {u.personal_weight_frequency:.0%}, importo {u.personal_weight_size:.0%}; resto da {u.population_profiles} profili)")
    print(f"\nMedia osservata: entrate {d.avg_monthly_income_chf:,.0f}, spese {d.avg_monthly_expenses_chf:,.0f}, netto {d.avg_monthly_net_chf:,.0f} CHF/mese")
    print(f"Ritmo di base:   netto {d.baseline_monthly_net_chf:,.0f} CHF/mese  |  sostenibile: {'si' if d.sustainable else 'NO'}")
    if d.first_negative_month:
        print(f"In rosso dal {d.first_negative_month} ({d.months_negative} mesi)")
    for a in s.opening_adjustments:
        print(f"Passo iniziale: prestito {a.lender} di {a.principal_chf:,.2f} CHF per coprire il rosso")
    for g in s.goals:
        print(f"Obiettivo: {g.name} - {g.target_chf:,.0f} CHF entro {g.target_date} ({g.priority})")
    for f in s.suggested_forks:
        print(f"Bivio suggerito: {f.event_type} ({f.event_date})")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="twin")
    sub = ap.add_subparsers(dest="cmd", required=True)
    pi = sub.add_parser("ingest"); pi.add_argument("--force", action="store_true")
    sub.add_parser("reconcile")
    pb = sub.add_parser("build"); pb.add_argument("profile_id"); pb.add_argument("-o", "--out")
    ps = sub.add_parser("show"); ps.add_argument("profile_id")
    sub.add_parser("list")
    a = ap.parse_args(argv)
    if a.cmd == "ingest":
        ingest(force=a.force); print("Tabelle pronte in data_cache/")
    elif a.cmd == "reconcile":
        s = summary(reconcile_all()); print(json.dumps(s, indent=2)); return 0 if not s["failed"] else 1
    elif a.cmd == "build":
        js = build_state(a.profile_id).model_dump_json(indent=2)
        if a.out:
            open(a.out, "w").write(js); print(f"Scritto {a.out}")
        else:
            print(js)
    elif a.cmd == "show":
        show(a.profile_id)
    elif a.cmd == "list":
        print(profiles()[["profile_id", "display_name", "age_at_start", "city", "employment_status", "household_type"]].to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
