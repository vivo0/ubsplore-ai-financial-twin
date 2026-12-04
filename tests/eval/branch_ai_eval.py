"""Rami scritti a parole, giocati a meta di un'altra partita (chiama il modello: pochi centesimi).

    .venv/bin/python -m tests.eval.branch_ai_eval [ripetizioni]

Ogni caso: linea di partenza, mese del bivio, frase. I controlli guardano il RISULTATO simulato
(entrate, spese, beni, debiti mese per mese), non il testo. Due controlli valgono per tutti:
il passato resta identico alla linea di partenza e la contabilita torna.
"""
from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor

from ai.composer import compose
from contracts.models import Action, Plan
from engine.registry import example_actions
from engine.simulate import simulate
from twin.build_state import build_state

A = lambda **k: Action(**k)  # noqa: E731
CAR = [A(kind="asset", label="Used car", amount=12000, rate=-0.12, start=24),
       A(kind="flow", label="Car running costs", amount=250, start=24, category="car")]
HOUSE = [A(kind="asset", label="Flat", amount=400000, rate=0.01, start=60),
         A(kind="loan", label="Mortgage", amount=320000, rate=0.02, term_months=300, start=60),
         A(kind="change", target="housing_rent", op="stop", start=60)]
LINES = {"today": [], "work": example_actions("work_now"), "master": example_actions("master"),
         "parttime": example_actions("master_parttime")}
LINES["work+car"] = LINES["work"] + CAR
LINES["work+house"] = LINES["work"] + HOUSE

f = lambda tr, t, key: sum(v for k, v in tr.months[t].flows.items() if k.startswith(key))  # noqa: E731
inc = lambda tr, t: tr.months[t].income_net  # noqa: E731
exp = lambda tr, t: tr.months[t].expenses  # noqa: E731
rent = lambda tr, t: -f(tr, t, "expense:housing_rent")  # noqa: E731
gross = lambda tr, t: f(tr, t, "gross:")  # noqa: E731
near = lambda a, b, tol=0.03: abs(a - b) <= tol * max(abs(b), 1) + 1  # noqa: E731

# (linea, mese, frase, {nome: funzione(figlio, genitore)})
CASES = [
    ("master", 12, "I drop out and take a full-time job paying 68000", {
        "pagato come lavoratore": lambda c, p: near(gross(c, 14), 68000 / 12, 0.06),
        "niente piu tasse universitarie": lambda c, p: all(f(c, t, "expense:education") == 0 for t in range(13, 60)),
        "il lavoro dopo il master non parte": lambda c, p: gross(c, 40) < gross(p, 40)}),
    ("work", 36, "I quit my job and take a year off travelling, then I go back to work at 75000", {
        "nessuno stipendio durante l'anno": lambda c, p: gross(c, 40) == 0,
        "nessuna entrata fantasma": lambda c, p: inc(c, 40) < 0.2 * inc(p, 40),
        "poi lavora di nuovo": lambda c, p: near(gross(c, 52), 75000 / 12 * 1.02, 0.08)}),
    ("work", 24, "I go down to 80% at work", {
        "stipendio circa -20%": lambda c, p: near(gross(c, 26) / gross(p, 26), 0.8, 0.03)}),
    ("work", 48, "I get a 15% raise", {
        "stipendio +15%": lambda c, p: near(gross(c, 50) / gross(p, 50), 1.15, 0.03)}),
    ("work", 24, "I move back in with my parents and pay no rent for two years", {
        "affitto zero": lambda c, p: rent(c, 30) == 0, "poi l'affitto torna": lambda c, p: near(rent(c, 50), rent(p, 50))}),
    ("work", 36, "I lose my job and it takes me 8 months to find another one at the same salary", {
        "stipendio fermo": lambda c, p: gross(c, 39) == 0, "poi riparte": lambda c, p: gross(c, 46) > 0.8 * gross(p, 46)}),
    ("work+car", 60, "I sell the car", {
        "nessun bene dopo": lambda c, p: c.months[62].assets < 1, "incasso nel mese": lambda c, p: c.months[60].cash > p.months[60].cash + 1000,
        "spese dell'auto finite": lambda c, p: f(c, 62, "expense:car") == 0}),
    ("work+house", 96, "I sell the flat, pay off the mortgage and go back to renting for 1800 a month", {
        "nessun bene": lambda c, p: c.months[98].assets < 1, "mutuo chiuso": lambda c, p: c.months[98].loans < 1,
        "paga circa 1800 in piu di spese": lambda c, p: near(exp(c, 98) - exp(p, 98), 1800 * 1.085, 0.2),
        "incassa la differenza": lambda c, p: c.months[96].cash > p.months[96].cash + 50000}),
    ("parttime", 12, "I switch to studying full time and stop working until I graduate", {
        "nessuno stipendio": lambda c, p: gross(c, 15) == 0, "lavora dopo la laurea": lambda c, p: gross(c, 60) > 3000}),
    ("today", 24, "My rent goes up by 200 francs", {
        "affitto +200": lambda c, p: near(rent(c, 26) - rent(p, 26), 200, 0.06)}),
    ("work", 60, "We have a child: childcare costs 1500 a month for four years and I work 60%", {
        "spese piu alte": lambda c, p: exp(c, 62) > exp(p, 62) + 1200, "stipendio ridotto": lambda c, p: near(gross(c, 62) / gross(p, 62), 0.6, 0.04),
        "nido finito dopo 4 anni": lambda c, p: exp(c, 110) < exp(p, 110) + 300}),
    ("work", 12, "I take a 20000 loan at 5% over 5 years to buy a 20000 car", {
        "prestito": lambda c, p: near(c.months[12].loans, 20000, 0.01), "bene": lambda c, p: c.months[13].assets > 15000,
        "estinto": lambda c, p: c.months[75].loans < 1}),
    ("work", 36, "I do a 6-month internship in Berlin paying 2500 euros a month, then come back to my current job", {
        "pagato in Germania": lambda c, p: 0 < inc(c, 38) < inc(p, 38), "poi stesso stipendio di prima": lambda c, p: near(gross(c, 46), gross(p, 46), 0.05)}),
    ("master", 24, "Instead of working in Switzerland after the master's I move to Berlin and work there", {
        "niente stipendio svizzero": lambda c, p: f(c, 30, "social_contributions") == 0,
        "stipendio estero": lambda c, p: inc(c, 30) > 1500}),
    ("work", 72, "I retire early and live on 2500 a month from my savings", {
        "nessuno stipendio": lambda c, p: gross(c, 75) == 0}),
    ("work", 24, "Undo the job: I go back to university full time for a master's", {
        "nessuno stipendio durante gli studi": lambda c, p: gross(c, 30) == 0,
        "tasse universitarie": lambda c, p: any(f(c, t, "expense:") != f(p, t, "expense:") for t in range(24, 48))}),
]


_STATES: dict = {}


def _state(pid):
    if pid not in _STATES:
        import pandas as pd
        st = build_state(pid, include_history=False)
        _STATES[pid] = (st, str(pd.Period(st.as_of[:7], "M") + 1))
    return _STATES[pid]


cur = lambda tr, t: f(tr, t, "income:")  # entrate osservate (stipendio o sostegno di oggi)  # noqa: E731
cashd = lambda c, p, t: c.months[t].cash - p.months[t].cash  # noqa: E731
same_after = lambda c, p, t: abs(c.months[t].net_worth - p.months[t].net_worth) < 0.05  # noqa: E731
RET, RET2, DEBT, FAM, UNEMP, PART, SELF, STUD, OLD = "P00006", "P00002", "P00108", "P00021", "P00045", "P00014", "P00023", "P00031", "P00003"

# Altri profili: (profilo, linea, mese, frase, controlli). Qui le entrate di oggi NON sono un "lavoro" del piano.
MORE = [
    # --- pensionati --------------------------------------------------------------------------
    (RET, "today", 12, "I move to a smaller flat and my rent drops to 1000", {
        "affitto circa 1000": lambda c, p: near(rent(c, 14), 1000, 0.05), "pensione invariata": lambda c, p: near(cur(c, 14), cur(p, 14))}),
    (RET, "today", 24, "I take a small part-time job paying 1500 net a month for three years", {
        "entrate +1500": lambda c, p: near(inc(c, 30) - inc(p, 30), 1500, 0.15), "pensione resta": lambda c, p: near(cur(c, 30), cur(p, 30)) or cur(c, 30) > cur(p, 30),
        "poi finisce": lambda c, p: near(inc(c, 70), inc(p, 70))}),
    (RET, "today", 0, "I give 30000 to my grandchildren", {
        "30000 in meno": lambda c, p: near(-cashd(c, p, 0), 30000, 0.01), "una volta sola": lambda c, p: near(-cashd(c, p, 60), 30000, 0.01)}),
    (RET, "today", 36, "I buy a camper van for 45000 and sell it after five years", {
        "bene": lambda c, p: c.months[40].assets > 20000, "venduto": lambda c, p: c.months[98].assets < 1}),
    (RET2, "today", 0, "I cut restaurants, leisure and travel by half", {
        "spese piu basse": lambda c, p: exp(c, 6) < exp(p, 6) - 40, "affitto invariato": lambda c, p: near(rent(c, 6), rent(p, 6))}),
    (RET2, "today", 24, "I move into a retirement home that costs 4500 a month all included", {
        "spese circa 4500+": lambda c, p: exp(c, 30) > 4300, "niente piu affitto di prima": lambda c, p: rent(c, 30) == 0 or near(rent(c, 30), 4500, 0.1)}),
    # --- occupata con un debito ---------------------------------------------------------------
    (DEBT, "today", 12, "I change job and earn 95000 gross a year", {
        "nuovo stipendio": lambda c, p: near(gross(c, 14), 95000 / 12, 0.05), "vecchio stipendio fermo": lambda c, p: cur(c, 14) < 0.1 * cur(p, 14)}),
    (DEBT, "today", 24, "I go down to 60% for two years, then back to full time", {
        "entrate x0.6": lambda c, p: near(cur(c, 30) / cur(p, 30), 0.6, 0.03), "poi come prima": lambda c, p: near(cur(c, 60), cur(p, 60))}),
    (DEBT, "today", 48, "My salary is cut by 10%", {"entrate x0.9": lambda c, p: near(cur(c, 50) / cur(p, 50), 0.9, 0.02)}),
    (DEBT, "today", 0, "I start investing 500 a month", {
        "investimenti crescono": lambda c, p: c.months[24].investments > p.months[24].investments + 10000}),
    (DEBT, "today", 36, "I lose my job and stay without any income for 6 months, then I find the same salary again", {
        "senza entrate": lambda c, p: inc(c, 38) < 0.1 * inc(p, 38), "poi riprende": lambda c, p: inc(c, 44) > 0.85 * inc(p, 44)}),
    (DEBT, "today", 0, "I pay off my personal loan in full with my savings", {
        "debito a zero": lambda c, p: c.months[2].debt < 1000, "niente piu interessi": lambda c, p: f(c, 6, "interest:") == 0}),
    # --- famiglia ----------------------------------------------------------------------------
    (FAM, "today", 12, "We have a second child: 1200 a month of childcare for four years", {
        "spese +1200": lambda c, p: near(exp(c, 20) - exp(p, 20), 1200, 0.15), "finisce dopo 4 anni": lambda c, p: near(exp(c, 70), exp(p, 70))}),
    (FAM, "today", 24, "We buy a house for 900000 with 200000 of our own money and a mortgage at 2% over 25 years, and stop paying rent", {
        "casa": lambda c, p: near(c.months[24].assets, 900000, 0.01), "mutuo 700000": lambda c, p: near(c.months[24].loans, 700000, 0.01),
        "affitto zero": lambda c, p: rent(c, 26) == 0, "200000 dal conto": lambda c, p: near(-cashd(c, p, 24), 200000, 0.05)}),
    (FAM, "today", 60, "My partner goes back to work and brings home 3000 net a month", {
        "entrate +3000": lambda c, p: near(inc(c, 62) - inc(p, 62), 3000, 0.1), "il mio stipendio resta": lambda c, p: near(cur(c, 62) - cur(p, 62), 0) or cur(c, 62) > cur(p, 62)}),
    (FAM, "today", 36, "We move from Zurich to Bern and the rent goes down by 600", {
        "affitto -600": lambda c, p: near(rent(p, 40) - rent(c, 40), 600, 0.08)}),
    # --- disoccupata -------------------------------------------------------------------------
    (UNEMP, "today", 6, "I find a full-time job paying 58000", {
        "stipendio": lambda c, p: near(gross(c, 8), 58000 / 12, 0.05), "sussidio di prima fermo": lambda c, p: cur(c, 8) < 0.1 * cur(p, 8)}),
    (UNEMP, "today", 0, "I move to a cheaper room for 700 a month", {"affitto 700": lambda c, p: near(rent(c, 3), 700, 0.05)}),
    (UNEMP, "today", 0, "I retrain for a year, the course costs 6000, and then I get a job at 65000", {
        "costo del corso": lambda c, p: c.months[11].net_worth < p.months[11].net_worth - 5000, "poi stipendio": lambda c, p: near(gross(c, 14), 65000 / 12, 0.06)}),
    # --- part-time, autonoma, studente, vicino alla pensione ------------------------------------
    (PART, "today", 12, "I go full time and my income doubles", {"entrate x2": lambda c, p: near(inc(c, 14) / inc(p, 14), 2.0, 0.06)}),
    (SELF, "today", 24, "Bad year: my income drops by 40% for twelve months", {
        "entrate x0.6": lambda c, p: near(cur(c, 30) / cur(p, 30), 0.6, 0.03), "poi come prima": lambda c, p: near(cur(c, 40), cur(p, 40))}),
    (SELF, "today", 0, "I buy equipment for 25000 with a 25000 loan at 6% over 3 years", {
        "prestito": lambda c, p: near(c.months[0].loans - p.months[0].loans, 25000, 0.01), "estinto dopo 3 anni": lambda c, p: c.months[38].loans - p.months[38].loans < 1,
        "bene": lambda c, p: c.months[2].assets > 15000}),
    (STUD, "today", 12, "I finish my studies and start working at 70000", {
        "stipendio": lambda c, p: near(gross(c, 14), 70000 / 12, 0.05), "niente piu tasse universitarie": lambda c, p: f(c, 20, "expense:education") == 0 and f(c, 26, "expense:education") == 0}),
    (OLD, "today", 60, "I retire at 65: my salary stops and I get a pension of 4500 a month", {
        "entrate circa 4500": lambda c, p: near(inc(c, 62), 4500, 0.12), "stipendio fermo": lambda c, p: inc(c, 62) < 0.7 * inc(p, 62)}),
    (OLD, "today", 12, "I work 80% until retirement", {"entrate x0.8": lambda c, p: near(cur(c, 14) / cur(p, 14), 0.8, 0.03)}),
    # --- frasi insidiose (Alexia) ---------------------------------------------------------------
    ("P00001", "work", 24, "Nothing changes this year", {"identico al genitore": lambda c, p: same_after(c, p, 119)}),
    ("P00001", "work", 24, "I win 50000 in the lottery", {"50000 in piu": lambda c, p: near(c.months[24].net_worth - p.months[24].net_worth, 50000, 0.01)}),
    ("P00001", "work", 36, "Dal 2031 mi trasferisco a Zurigo e l'affitto sale a 1800", {
        "prima del 2031 affitto uguale": lambda c, p: near(rent(c, 40), rent(p, 40)), "dal 2031 affitto 1800": lambda c, p: near(rent(c, 50), 1800, 0.12)}),
    ("P00001", "work+car", 72, "I replace my car with a new one that costs 30000", {
        "bene nuovo": lambda c, p: c.months[73].assets > 25000, "vecchia venduta (incasso)": lambda c, p: -cashd(c, p, 72) < 29500}),
    ("P00001", "master", 30, "I ask to work 80% to do a PhD on the side", {"stipendio x0.8": lambda c, p: near(gross(c, 32) / gross(p, 32), 0.8, 0.03)}),
    ("P00001", "work", 48, "I get married and we split the rent", {"affitto dimezzato": lambda c, p: near(rent(c, 50) / rent(p, 50), 0.5, 0.05)}),
    ("P00001", "work", 12, "I spend 3000 on a holiday every summer", {
        "una volta l'anno": lambda c, p: sum(exp(c, t) > exp(p, t) + 2000 for t in range(12, 36)) == 2}),
    ("P00001", "master", 12, "I pause my studies for a year to work full time at 60000, then finish the master's", {
        "lavora durante la pausa": lambda c, p: near(gross(c, 15), 60000 / 12, 0.06), "si laurea dopo": lambda c, p: gross(c, 60) > 5000}),
    ("P00001", "work", 60, "I quit and start my own company: no income for the first year, then 9000 net a month", {
        "primo anno senza entrate": lambda c, p: inc(c, 64) < 0.1 * inc(p, 64), "poi 9000": lambda c, p: near(inc(c, 76), 9000, 0.15)}),
]


def one(case):
    pid, line, m, q, checks = case if len(case) == 5 else ("P00001", *case)
    state, start_month = _state(pid)
    base = LINES[line]
    parent = simulate(state, Plan(id="p", name="p", actions=base))
    import time
    t0 = time.time()
    try:
        for attempt in range(8):                       # i conti nuovi hanno un limite di chiamate al minuto
            try:
                t0 = time.time()
                r = compose(q, state, start_month, at_month=m, base=base)
                break
            except Exception as e:  # noqa: BLE001
                if "429" not in str(e) or attempt == 7:
                    raise
                time.sleep(15 + 5 * attempt)
        child = simulate(state, r["plan"], assumptions=r["assumptions"] or None)
    except Exception as e:  # noqa: BLE001
        return {"q": q, "line": f"{pid} {line}", "m": m, "fail": [f"ERRORE {type(e).__name__}: {str(e)[:90]}"], "n": len(checks) + 2, "notes": ""}
    res = dict(checks)
    res["passato intatto"] = lambda c, p: all(abs(a.net_worth - b.net_worth) < 0.05 for a, b in zip(c.months[:m], p.months[:m]))
    res["contabilita"] = lambda c, p: c.checks["n_failed"] == 0
    fail = []
    for name, fn in res.items():
        try:
            if not fn(child, parent):
                fail.append(name)
        except Exception as e:  # noqa: BLE001
            fail.append(f"{name} (errore {type(e).__name__})")
    u = r["usage"]
    return {"sec": time.time() - t0, "cost": float(u.get("cost") or 0), "tin": u.get("prompt_tokens", 0), "tout": u.get("completion_tokens", 0),
            "q": q, "line": f"{pid} {line}", "m": m, "fail": fail, "n": len(res), "notes": r["not_supported"] or "",
            "acts": [f"{a.kind}:{a.label or a.target}@{a.offset + a.start}" for a in r["new_actions"]], "ended": r["ended"]}


def main(reps=1):
    jobs = [c for c in CASES + MORE for _ in range(reps)]
    for c in jobs:
        _state(c[0] if len(c) == 5 else "P00001")
    import os
    with ThreadPoolExecutor(int(os.environ.get("EVAL_THREADS", "8"))) as ex:
        out = list(ex.map(one, jobs))
    ok = sum(not o["fail"] for o in out)
    for o in out:
        print(("ok   " if not o["fail"] else "FAIL ") + f"[{o['line']} @{o['m']}] {o['q']}")
        if o["fail"]:
            print("       falliti:", "; ".join(o["fail"]))
            print("       azioni:", o.get("acts"), "terminate:", o.get("ended"))
            if o["notes"]:
                print("       non incluso:", o["notes"][:160])
    by = {}
    for o in out:
        k = o["line"].split()[0]
        by.setdefault(k, [0, 0])
        by[k][0] += not o["fail"]
        by[k][1] += 1
    print("\nper profilo:", "  ".join(f"{k} {a}/{b}" for k, (a, b) in by.items()))
    good = [o for o in out if "sec" in o]
    if good:
        print(f"tempo medio {sum(o['sec'] for o in good) / len(good):.1f}s (max {max(o['sec'] for o in good):.0f}s), "
              f"costo totale {sum(o['cost'] for o in good):.3f} USD, per ramo {sum(o['cost'] for o in good) / len(good):.4f} USD, "
              f"errori di chiamata {len(out) - len(good)}")
    print(f"{ok}/{len(out)} rami corretti")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 1)
