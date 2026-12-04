"""Banco di prova dei rami: relazioni che devono valere SEMPRE, provate su molti profili.

Non serve conoscere la risposta giusta: basta sapere che due piani devono dare lo stesso risultato,
o che uno non puo essere peggiore dell'altro. Ogni violazione e un bug del motore.

    .venv/bin/python -m tests.eval.branch_checks [n_profili]
"""
from __future__ import annotations

import random
import sys
from collections import defaultdict

from contracts.models import Action, Plan
from engine.simulate import Dice, simulate
from engine.world import central_world
from engine.registry import default_assumptions
from twin.build_state import build_state
from twin.sources import profiles

TOL = 0.05
A = lambda **k: Action(**k)  # noqa: E731


def run(state, actions, horizon=120, dice=None, assumptions=None):
    return simulate(state, Plan(id="t", name="t", actions=list(actions)), horizon=horizon, dice=dice, assumptions=assumptions)


def nw(tr):
    return [m.net_worth for m in tr.months]


def same(a, b, lo=0, hi=None):
    hi = len(a) if hi is None else hi
    d = max((abs(x - y) for x, y in zip(a[lo:hi], b[lo:hi])), default=0.0)
    return d <= TOL, d


def geq(a, b, lo=0):
    d = min((x - y for x, y in zip(a[lo:], b[lo:])), default=0.0)
    return d >= -TOL, -d


def checks(state, rng):
    """Restituisce (nome, ok, scarto massimo in CHF, nota)."""
    out = []
    base = run(state, [])
    B = nw(base)
    exp_cats = [x.category for x in state.expenses if x.kind != "scheduled" and x.monthly_chf > 0]
    inc_cats = [x.category for x in state.income if x.kind != "scheduled"]
    cat = rng.choice(exp_cats)
    k = rng.choice([12, 24, 36, 60, 84])
    amt = rng.choice([50, 200, 750, 2000])
    flow = lambda **kw: A(kind="flow", label="x", amount=amt, start=k, **kw)  # noqa: E731

    def add(name, ok_d, note=""):
        out.append((name, ok_d[0], ok_d[1], note))

    # --- il ramo non tocca il passato --------------------------------------------------------
    for nm, acts in {
        "spesa": [flow()], "entrata": [flow(direction="in")],
        "lavoro": [A(kind="job", label="j", gross_annual=70000, start=k, replaces=inc_cats)],
        "taglio": [A(kind="change", target=cat, op="scale", factor=0.5, start=k)],
        "prestito+bene": [A(kind="loan", label="l", amount=20000, rate=0.04, term_months=60, start=k),
                          A(kind="asset", label="a", amount=20000, rate=-0.1, start=k)],
        "investo": [A(kind="transfer", amount=300, start=k)],
    }.items():
        add(f"passato intatto / {nm}", same(B, nw(run(state, acts)), 0, k), f"bivio al mese {k}")

    # --- azioni nulle = nessun cambiamento ---------------------------------------------------
    nulls = {
        "spesa di 0": [A(kind="flow", label="x", amount=0, start=k)],
        "moltiplica per 1": [A(kind="change", target=cat, op="scale", factor=1.0, start=k)],
        "moltiplica tutto per 1": [A(kind="change", target="*", op="scale", factor=1.0, start=k)],
        "investo 0": [A(kind="transfer", amount=0, start=k)],
        "prestito di 0": [A(kind="loan", label="l", amount=0, rate=0.05, term_months=24, start=k)],
        "bene da 0": [A(kind="asset", label="a", amount=0, rate=0.02, start=k)],
        "azione gia finita": [A(kind="flow", label="x", amount=amt, start=k, end=k)],
    }
    for nm, acts in nulls.items():
        add(f"azione nulla / {nm}", same(B, nw(run(state, acts))))

    # --- modi diversi di dire la stessa cosa -------------------------------------------------
    eq = {
        "200 = 100 + 100": ([flow()], [A(kind="flow", label="x", amount=amt / 2, start=k)] * 2),
        "start = offset": ([flow()], [A(kind="flow", label="x", amount=amt, start=0, offset=k)]),
        "stop = moltiplica per 0": ([A(kind="change", target=cat, op="stop", start=k)],
                                    [A(kind="change", target=cat, op="scale", factor=0.0, start=k)]),
        "stop = imposta a 0": ([A(kind="change", target=cat, op="stop", start=k)],
                               [A(kind="change", target=cat, op="set", amount=0.0, start=k)]),
        "0.5 x 0.5 = 0.25": ([A(kind="change", target=cat, op="scale", factor=0.5, start=k)] * 2,
                             [A(kind="change", target=cat, op="scale", factor=0.25, start=k)]),
        "tutto x0.8 = ogni voce x0.8": ([A(kind="change", target="*", op="scale", factor=0.8, start=k)],
                                        [A(kind="change", target=x.category, op="scale", factor=0.8, start=k) for x in state.expenses]),
        "lavoro 100% a 40k = 50% a 80k": ([A(kind="job", label="j", gross_annual=40000, start=k)],
                                          [A(kind="job", label="j", gross_annual=80000, share=0.5, start=k)]),
        "EUR = CHF al cambio": ([A(kind="flow", label="x", amount=1000, currency="EUR", start=k)],
                                [A(kind="flow", label="x", amount=1000 * default_assumptions()["fx_eur_chf"], start=k)]),
        "una tantum = mensile per 1 mese": ([A(kind="flow", label="x", amount=amt, cadence="once", start=k)],
                                            [A(kind="flow", label="x", amount=amt, start=k, end=k + 1, index="none")]),
        "annuale in 12 mesi = mensile": ([A(kind="flow", label="x", amount=amt, cadence="yearly", months=list(range(1, 13)), start=k)],
                                         [flow()]),
    }
    for nm, (p, q) in eq.items():
        add(f"equivalenza / {nm}", same(nw(run(state, p)), nw(run(state, q))))

    # --- l'ordine delle azioni non conta -----------------------------------------------------
    mix = [flow(), A(kind="change", target=cat, op="scale", factor=0.7, start=k), A(kind="transfer", amount=200, start=k),
           A(kind="job", label="j", gross_annual=60000, start=k, replaces=inc_cats),
           A(kind="change", target=cat, op="set", amount=123.0, start=k + 12)]
    sh = mix[:]
    rng.shuffle(sh)
    add("ordine delle azioni", same(nw(run(state, mix)), nw(run(state, sh))))

    # --- orizzonte: 5 anni = i primi 5 anni di 10 --------------------------------------------
    add("orizzonte 60 = primi 60 di 120", same(nw(run(state, mix, horizon=60)), nw(run(state, mix)), 0, 60))

    # --- direzione: piu soldi non peggiora, piu spese non migliora ---------------------------
    add("piu entrate non peggiora", geq(nw(run(state, [flow(direction="in")])), B))
    add("piu spese non migliora", geq(B, nw(run(state, [flow()]))))
    add("tagliare una spesa non peggiora", geq(nw(run(state, [A(kind="change", target=cat, op="scale", factor=0.5, start=k)])), B))
    add("stipendio piu alto non peggiora", geq(
        nw(run(state, [A(kind="job", label="j", gross_annual=90000, start=k, replaces=inc_cats)])),
        nw(run(state, [A(kind="job", label="j", gross_annual=60000, start=k, replaces=inc_cats)]))))
    L = lambda r: [A(kind="loan", label="l", amount=15000, rate=r, term_months=48, start=k)]  # noqa: E731
    add("tasso piu alto non migliora", geq(nw(run(state, L(0.02))), nw(run(state, L(0.08)))))
    add("spesa che finisce prima non peggiora", geq(nw(run(state, [A(kind="flow", label="x", amount=amt, start=k, end=k + 12)])),
                                                    nw(run(state, [A(kind="flow", label="x", amount=amt, start=k, end=k + 36)]))))
    add("rimandare una spesa non peggiora (fine orizzonte)", (lambda a, b: (a[-1] >= b[-1] - TOL, b[-1] - a[-1]))(
        nw(run(state, [A(kind="flow", label="x", amount=amt, start=min(k + 24, 108))])), nw(run(state, [flow()]))))

    # --- cose che devono tornare come prima --------------------------------------------------
    tmp = run(state, [A(kind="job", label="temp", gross_annual=60000, start=k, end=k + 12, replaces=inc_cats)])
    inc_after, inc_base = tmp.months[min(k + 14, 119)].income_net, base.months[min(k + 14, 119)].income_net
    add("lavoro temporaneo: poi tornano le entrate di prima", (abs(inc_after - inc_base) <= max(1.0, 0.02 * abs(inc_base)), abs(inc_after - inc_base)),
        f"entrate dopo la fine {inc_after:.0f} contro {inc_base:.0f}")
    js = [A(kind="job", label="old", gross_annual=60000, start=0, replaces=inc_cats), A(kind="change", target="jobs", op="stop", start=k, end=k + 6),
          A(kind="job", label="stage", gross_annual=30000, start=k, end=k + 6)]
    pj = run(state, js)
    g = lambda lab, t: pj.months[t].flows.get(f"gross:{lab}", 0.0)  # noqa: E731
    add("pausa dal lavoro + stage: lo stage viene pagato, il vecchio no, poi il vecchio riprende",
        (g("stage", k + 2) > 0 and g("old", k + 2) == 0 and g("old", min(k + 8, 119)) > 0, 0.0))
    cut = run(state, [A(kind="change", target=cat, op="scale", factor=0.5, start=k, end=k + 12)])
    e1, e0 = cut.months[min(k + 14, 119)].expenses, base.months[min(k + 14, 119)].expenses
    add("taglio temporaneo: poi tornano le spese di prima", (abs(e1 - e0) <= 0.5, abs(e1 - e0)))

    # --- conti che si possono fare a mano (solo se la persona non va mai in rosso) -----------
    rich = base.sustainable and min(m.cash for m in base.months) > 60000 and not any(m.in_credit for m in base.months)
    if rich:
        t1 = nw(run(state, [A(kind="flow", label="x", amount=5000, cadence="once", start=k)]))
        add("a mano / una tantum di 5000 toglie 5000", (abs((B[-1] - t1[-1]) - 5000) <= TOL, abs((B[-1] - t1[-1]) - 5000)))
        t2 = nw(run(state, [A(kind="flow", label="x", amount=100, start=k, end=k + 12, index="none")]))
        add("a mano / 100 al mese per 12 mesi toglie 1200", (abs((B[-1] - t2[-1]) - 1200) <= TOL, abs((B[-1] - t2[-1]) - 1200)))
        t3 = nw(run(state, [A(kind="asset", label="a", amount=30000, rate=0.0, start=k)]))
        add("a mano / comprare un bene che non perde valore non cambia il patrimonio", same(B, t3))
        t4 = nw(run(state, [A(kind="asset", label="a", amount=30000, rate=0.0, start=k, end=k + 24)]))
        add("a mano / comprare e rivendere allo stesso prezzo", same(B, t4))
        t5 = nw(run(state, [A(kind="loan", label="l", amount=20000, rate=0.0, term_months=24, start=k)]))
        add("a mano / prestito a tasso zero non cambia il patrimonio", same(B, t5))
        t6 = run(state, [A(kind="loan", label="l", amount=20000, rate=0.06, term_months=24, start=k)])
        paid = sum(-v for m in t6.months for kk, v in m.flows.items() if kk == "interest:l")
        expect = 24 * (20000 * 0.005 / (1 - 1.005 ** -24)) - 20000
        m25 = min(k + 25, 119)
        add("a mano / interessi totali di un prestito a rate",
            (abs(paid - expect) <= 1.0 and (abs(t6.months[m25].loans - base.months[m25].loans) < 1 or k + 25 > 119), abs(paid - expect)),
            f"pagati {paid:.0f}, formula {expect:.0f}")
        t8 = run(state, [A(kind="loan", label="l", amount=20000, rate=0.06, term_months=60, start=k, end=k + 12)])
        m12 = min(k + 12, 119)
        add("a mano / prestito estinto in anticipo alla data di fine",
            (abs(t8.months[m12].loans - base.months[m12].loans) < 1 and t8.months[k + 11].loans - base.months[k + 11].loans > 1000,
             abs(t8.months[m12].loans - base.months[m12].loans)))
        t7 = run(state, [A(kind="flow", label="x", amount=100, start=k, condition="while_in_debt")])
        add("a mano / 'finche sono in debito' non scatta se non ho debiti", same(B, nw(t7)))

    if state.buckets.debts and rich:
        owed = sum(d.principal_chf for d in state.buckets.debts)
        rem_k = base.months[k].debt
        if rem_k > 1.0 and min(m.cash for m in base.months) > owed + 60000:
            pay = run(state, [A(kind="change", target="debts", op="stop", start=k)])
            add("debito osservato / estinguerlo lo azzera e non peggiora",
                (pay.months[k].debt <= 1.0 and pay.months[-1].net_worth >= B[-1] - TOL and pay.checks["n_failed"] == 0,
                 max(0.0, B[-1] - pay.months[-1].net_worth)))
            add("debito osservato / passato intatto", same(B, nw(pay), 0, k))
    # --- con i dadi: stessa sorte per piani uguali -------------------------------------------
    d1, d2 = Dice.roll(7, 3, 120), Dice.roll(7, 3, 120)
    add("dadi / piano vuoto = piano con azione nulla", same(nw(run(state, [], dice=d1)), nw(run(state, nulls["spesa di 0"], dice=d2))))
    add("dadi / passato intatto", same(nw(run(state, [], dice=Dice.roll(7, 3, 120))), nw(run(state, [flow()], dice=Dice.roll(7, 3, 120))), 0, k))

    said = [A(kind="job", label="j", gross_annual=70000, start=k, replaces=inc_cats, sources={"gross_annual": "user"})]
    est = [A(kind="job", label="j", gross_annual=70000, start=k, replaces=inc_cats, sources={"gross_annual": "estimate"})]
    def first_pay(acts, seed):
        tr = run(state, acts, dice=Dice.roll(seed, 1, 120))
        return next((m.flows["gross:j"] / tr_w for m, tr_w in zip(tr.months, central_world(120, default_assumptions()).wage_index) if "gross:j" in m.flows), 0.0)
    pays = {round(first_pay(said, sd) , 0) for sd in (1, 2, 3)}
    add("dadi / uno stipendio detto dalla persona non oscilla", (len(pays) == 1, 0.0))
    add("dadi / uno stipendio stimato oscilla", (len({round(first_pay(est, sd), 0) for sd in (1, 2, 3)}) > 1, 0.0))
    # --- contabilita -------------------------------------------------------------------------
    for nm, acts in {"misto": mix, "prestito+bene": [A(kind="loan", label="l", amount=50000, rate=0.05, term_months=120, start=k),
                                                    A(kind="asset", label="a", amount=80000, rate=0.01, start=k, end=k + 30)]}.items():
        tr = run(state, acts)
        add(f"contabilita / {nm}", (tr.checks["n_failed"] == 0, float(tr.checks["n_failed"])), ",".join(tr.checks["failed"][:2]))
    return out


def main(n=60, seed=1):
    rng = random.Random(seed)
    p = profiles()
    ids = ["P00001"]
    for _, g in p.groupby("employment_status"):
        ids += rng.sample(list(g.profile_id), min(len(g), max(2, n // 6)))
    ids = list(dict.fromkeys(ids))[:n]
    res = defaultdict(list)
    for pid in ids:
        st = build_state(pid, include_history=False)
        try:
            for name, ok, d, note in checks(st, rng):
                res[name].append((ok, d, pid, note))
        except Exception as e:  # un'eccezione e gia un bug
            res[f"ECCEZIONE {type(e).__name__}: {str(e)[:80]}"].append((False, 0.0, pid, ""))
    bad = 0
    print(f"{len(ids)} profili, {len(res)} relazioni, {sum(len(v) for v in res.values())} prove\n")
    for name, v in res.items():
        f = [x for x in v if not x[0]]
        bad += bool(f)
        tag = "ok  " if not f else "FAIL"
        extra = "" if not f else f"  {len(f)}/{len(v)} profili, scarto max {max(x[1] for x in f):,.0f} CHF, es. {f[0][2]} {f[0][3]}"
        print(f"{tag} {name}{extra}")
    print(f"\nrelazioni violate: {bad} su {len(res)}")
    return bad


if __name__ == "__main__":
    sys.exit(1 if main(int(sys.argv[1]) if len(sys.argv) > 1 else 60) else 0)
