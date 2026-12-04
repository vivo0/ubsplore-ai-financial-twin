"""Il linguaggio del motore: controllo e descrizione delle azioni.

Un piano e una lista di azioni (contracts.Action). Qui si controlla che una lista scritta da altri
(una persona, l'IA) sia ben formata e plausibile, e la si ridice in parole semplici perche chi l'ha
chiesta possa verificarla prima di guardare i numeri.
"""
from __future__ import annotations

import pandas as pd

from contracts.models import Action, TwinState
from .registry import assumptions_registry, tax_table

SPECIAL_TARGETS = {"*", "non_essential", "jobs"}
# intervalli di plausibilita: oltre questi il valore viene riportato dentro, con un avviso
BOUNDS = {
    "amount": (0.0, 5_000_000.0), "factor": (0.0, 5.0), "share": (0.05, 1.5), "gross_annual": (0.0, 1_000_000.0),
    "growth_real": (-0.05, 0.15), "term_months": (1, 480),
}
SHARE_BOUNDS = {"purchase_cost_rate": (0.0, 0.2), "upkeep_rate": (0.0, 0.2)}
RATE_BOUNDS = {"loan": (0.0, 0.25), "asset": (-0.5, 0.2)}
REQUIRED = {"flow": ["amount"], "job": ["gross_annual"], "change": ["target", "op"], "transfer": ["amount"],
            "loan": ["amount", "rate", "term_months"], "asset": ["amount"]}


def validate(actions: list[Action], state: TwinState, horizon: int = 120,
             currencies: tuple = ("CHF", "EUR", "USD", "GBP")) -> tuple[list[Action], list[str]]:
    reg = assumptions_registry()
    reg_keys = set(reg) | {"salary_entry_gross"}          # derivato nel motore dal vantaggio del master
    expense_cats = {x.category for x in state.expenses}
    income_cats = {x.category for x in state.income}
    out: list[Action] = []
    warns: list[str] = []
    for i, a in enumerate(actions):
        d = a.model_dump()
        name = a.label or f"{a.kind} #{i + 1}"
        for fld, ref in list(a.refs.items()):
            if ref.lstrip("@") not in reg_keys or fld not in Action.model_fields:
                warns.append(f"{name}: riferimento sconosciuto {fld} -> {ref}, ignorato")
                d["refs"].pop(fld)
        has = lambda f: d.get(f) is not None or f in d["refs"]  # noqa: E731
        missing = [f for f in REQUIRED[a.kind] if not has(f)]
        if a.kind == "change" and not missing:
            if a.op == "scale" and not has("factor"):
                missing.append("factor")
            if a.op == "set" and not has("amount"):
                missing.append("amount")
        if missing:
            warns.append(f"{name}: manca {', '.join(missing)}, azione ignorata")
            continue
        debt_ids = {x.liability_id for x in state.buckets.debts}
        if a.kind == "change" and a.target in debt_ids | {"debts"} and (a.op != "stop" or not debt_ids):
            warns.append(f"{name}: un debito si puo solo estinguere (op stop), azione ignorata")
            continue
        if a.kind == "change" and a.target not in expense_cats | income_cats | SPECIAL_TARGETS | debt_ids | {"debts"}:
            warns.append(f"{name}: la voce '{a.target}' non esiste, azione ignorata")
            continue
        for fld, (lo, hi) in {**BOUNDS, **SHARE_BOUNDS, **({"rate": RATE_BOUNDS[a.kind]} if a.kind in RATE_BOUNDS else {})}.items():
            v = d.get(fld)
            if v is not None and fld not in d["refs"] and not lo <= v <= hi:
                d[fld] = type(v)(min(max(v, lo), hi))
                warns.append(f"{name}: {fld} = {v:g} fuori da [{lo:g}..{hi:g}], usato {d[fld]:g}")
        if "end" in d["refs"] or "start" in d["refs"]:
            d["start"], d["offset"] = a.start, a.offset          # registry-driven times stay relative to offset
            if a.end is not None and "end" not in d["refs"]:
                d["end"] = max(a.end, 1)
        else:
            s = min(max(a.offset + a.start, 0), horizon - 1)
            d["start"], d["offset"] = s, 0
            if a.end is not None:
                e = a.offset + a.end
                d["end"] = None if e >= horizon else max(e, s + 1)
        d["months"] = sorted({m for m in a.months if 1 <= m <= 12})
        if a.kind == "flow" and a.cadence == "yearly" and not d["months"]:
            d["cadence"] = "monthly"
            warns.append(f"{name}: yearly cadence without months treated as monthly")
        if a.currency not in currencies:
            warns.append(f"{name}: currency {a.currency} unsupported, defaulted to CHF")
            d["currency"] = "CHF"
        if a.kind == "job":
            if a.tax_region not in tax_table() and a.tax_region != "DE-flat":
                warns.append(f"{name}: tax_region '{a.tax_region}' not in indicative table, using CH-VD")
                d["tax_region"] = "CH-VD"
            d["replaces"] = [r for r in a.replaces if r in income_cats]
        if a.kind == "flow" and a.direction == "out" and a.cadence != "once" and not a.category:
            d["category"] = "other"
        if a.kind == "flow" and a.direction == "in" and a.category:
            income_cats.add(a.category)
        if a.kind == "flow" and a.direction == "out" and a.category:
            expense_cats.add(a.category)
        out.append(Action(**d))
    return out, warns


# --------------------------------------------------------------------------- #
# Descrizione in parole semplici
# --------------------------------------------------------------------------- #
_T = {
    "en": {"from": "From", "until": "until", "once": "once", "monthly": "a month", "yearly": "each", "in": "money in", "out": "expense",
           "job": "job", "gross": "gross a year", "share": "of full time", "replaces": "replaces", "scale": "×", "set": "set to",
           "stop": "stopped", "transfer": "invest", "loan": "loan", "over": "over", "months": "months", "at": "at",
           "asset": "buy", "value": "value changes", "ayear": "a year", "sold": "sold in",
           "always": "", "while_in_debt": "only while in debt", "while_debt_free": "only while debt-free", "while_unemployed": "only while unemployed",
           "user": "you said", "registry": "from the assumptions", "estimate": "AI estimate", "all": "all expenses",
           "non_essential": "non-essential expenses", "jobs": "salary", "growth": "real growth a year"},
    "it": {"from": "Da", "until": "fino a", "once": "una volta", "monthly": "al mese", "yearly": "ogni", "in": "entrata", "out": "spesa",
           "job": "lavoro", "gross": "lordi l'anno", "share": "del tempo pieno", "replaces": "sostituisce", "scale": "×", "set": "portata a",
           "stop": "fermata", "transfer": "investi", "loan": "prestito", "over": "in", "months": "mesi", "at": "al",
           "asset": "acquisto", "value": "il valore cambia del", "ayear": "l'anno", "sold": "venduto a",
           "always": "", "while_in_debt": "solo finche c'e debito", "while_debt_free": "solo senza debito", "while_unemployed": "solo se senza lavoro",
           "user": "detto da te", "registry": "dalle ipotesi", "estimate": "stima dell'IA", "all": "tutte le spese",
           "non_essential": "spese non essenziali", "jobs": "stipendio", "growth": "crescita reale l'anno"},
}
_MON = {"en": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
        "it": ["gen", "feb", "mar", "apr", "mag", "giu", "lug", "ago", "set", "ott", "nov", "dic"]}


def _money(v: float, cur: str) -> str:
    return f"{cur} {v:,.0f}".replace(",", "'")


def describe(a: Action, start_month: str, assumptions: dict[str, float], lang: str = "en") -> dict:
    """Una riga leggibile per un'azione, con la provenienza di ogni numero."""
    T, M = _T[lang], _MON[lang]
    ass = dict(assumptions)
    if "salary_entry_gross" not in ass and "salary_master_gross" in ass and "master_premium" in ass:
        ass["salary_entry_gross"] = ass["salary_master_gross"] * (1.0 - ass["master_premium"])
    val = lambda f: ass.get(a.refs[f].lstrip("@")) if f in a.refs else getattr(a, f)  # noqa: E731
    p0 = pd.Period(start_month, "M")
    when = lambda t: (lambda p: f"{M[p.month - 1]} {p.year}")(p0 + int(t))  # noqa: E731
    s = a.offset + int(val("start") or 0)
    e = None if val("end") is None else a.offset + int(val("end"))
    span = f"{T['from']} {when(s)}" + (f" {T['until']} {when(e)}" if e is not None and a.kind != "asset" else "")
    name = a.label or (a.category or a.target or a.kind).replace("_", " ")
    if a.kind == "flow":
        how = T["once"] if a.cadence == "once" else T["monthly"] if a.cadence == "monthly" else \
            f"{T['yearly']} {', '.join(M[m - 1] for m in a.months)}"
        if a.cadence == "once":
            span = when(s)
        text = f"{span}: {name} — {T[a.direction]} {_money(val('amount'), a.currency)} {how}"
    elif a.kind == "job":
        text = f"{span}: {T['job']} “{name}” — {_money(val('gross_annual') * (val('share') or 1), a.currency)} {T['gross']}"
        if (val("share") or 1) != 1:
            text += f" ({val('share'):.0%} {T['share']})"
        if val("growth_real"):
            text += f", +{val('growth_real'):.1%} {T['growth']}"
        text += (", " + ({"en": "already secured (no job search)", "it": "posto gia ottenuto (nessuna ricerca)"} if a.secured else
                         {"en": "after a job search", "it": "dopo una ricerca di lavoro"})[lang])
        if a.replaces:
            text += f"; {T['replaces']} {', '.join(r.replace('_', ' ') for r in a.replaces)}"
    elif a.kind == "change":
        tgt = {"*": T["all"], "non_essential": T["non_essential"], "jobs": T["jobs"]}.get(a.target, (a.target or "").replace("_", " "))
        what = T["stop"] if a.op == "stop" else f"{T['set']} {_money(val('amount'), a.currency)} {T['monthly']}" if a.op == "set" \
            else f"{T['scale']} {val('factor'):g}"
        text = f"{span}: {tgt} {what}"
    elif a.kind == "transfer" and a.target == "from_pension":
        what = "take from pension savings" if lang == "en" else "prelievo dalla previdenza"
        text = f"{when(s)}: {what} {_money(val('amount'), a.currency)}"
    elif a.kind == "transfer":
        text = f"{span}: {T['transfer']} {_money(val('amount'), a.currency)} {T['monthly']}"
    elif a.kind == "loan":
        en = lang == "en"
        rate = (("short rate + " if en else "tasso a breve + ") if a.rate_basis == "short_rate_plus" else "") + f"{val('rate'):.1%}"
        how = {"annuity": "", "linear": ", equal capital instalments" if en else ", quote di capitale costanti",
               "interest_only": ", interest only" if en else ", solo interessi"}[a.amortization]
        text = f"{when(s)}: {T['loan']} “{name}” {_money(val('amount'), a.currency)} {T['at']} {rate}, {T['over']} {val('term_months')} {T['months']}{how}"
    else:
        text = f"{when(s)}: {T['asset']} “{name}” {_money(val('amount'), a.currency)}"
        if val("rate"):
            text += f"; {T['value']} {val('rate'):+.0%} {T['ayear']}"
        if val("purchase_cost_rate"):
            text += f"; {'purchase costs' if lang == 'en' else 'spese di acquisto'} {val('purchase_cost_rate'):.1%}"
        if val("upkeep_rate"):
            text += f"; {'upkeep' if lang == 'en' else 'manutenzione'} {val('upkeep_rate'):.1%} {T['ayear']}"
        if e is not None:
            text += f"; {T['sold']} {when(e)}"
    if a.condition != "always":
        text += f" ({T[a.condition]})"
    srcs = {f: ("registry" if f in a.refs else a.sources.get(f, "user")) for f in
            ("amount", "gross_annual", "factor", "rate", "share", "growth_real", "term_months")
            if (f in a.refs or getattr(a, f) not in (None, 0.0, 1.0) or f in a.sources) and (f in a.refs or f in a.sources)}
    main = {"job": "gross_annual", "change": "amount" if a.op == "set" else "factor"}.get(a.kind, "amount")
    worst = "estimate" if "estimate" in srcs.values() else srcs.get(main, "user")
    mv = val(main)
    value = None if mv is None else (f"{mv:g}" if main == "factor" else _money(mv * ((val("share") or 1) if a.kind == "job" else 1), a.currency))
    return {"text": text, "source": worst, "source_label": T[worst], "kind": a.kind, "name": name, "value": value,
            "refs": {f: r.lstrip("@") for f, r in a.refs.items()}}
