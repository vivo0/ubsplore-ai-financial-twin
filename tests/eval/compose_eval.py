"""Misura del compositore su domande vere (chiama il modello: costa pochi centesimi).

    .venv/bin/python -m tests.eval.compose_eval [modello]

Ogni caso ha controlli sulla STRUTTURA delle azioni (non sul testo): tipi presenti, mese d'inizio,
numeri detti dalla persona riportati esatti, stime dichiarate, e il motore deve girare senza errori.
"""
from __future__ import annotations

import sys
import time
from concurrent.futures import ThreadPoolExecutor

from ai.composer import compose
from engine.registry import example_actions
from engine.simulate import simulate
from twin.build_state import build_state

K = lambda r, kind: [a for a in r["new_actions"] if a.kind == kind]  # noqa: E731
START = lambda a: a.offset + a.start  # noqa: E731


def has(r, kind, **f):
    for a in K(r, kind):
        if all((getattr(a, k) == v) if not callable(v) else v(getattr(a, k)) for k, v in f.items()):
            return True
    return False


near = lambda x, tol=0.01: (lambda v: v is not None and abs(v - x) <= abs(x) * tol)  # noqa: E731
CASES = [
    # (domanda, mese del bivio, piano di base, controlli {nome: funzione(r)})
    ("I buy a used car for 12000 in 2028", 0, None, {
        "asset 12000": lambda r: has(r, "asset", amount=near(12000)), "starts 2028": lambda r: START(K(r, "asset")[0]) == 12,
        "user number": lambda r: K(r, "asset")[0].sources.get("amount") == "user",
        "running costs estimated": lambda r: any(a.sources.get("amount") == "estimate" for a in K(r, "flow"))}),
    ("I get a flatmate and my rent halves", 0, None, {
        "rent x0.5": lambda r: has(r, "change", target="housing_rent", op="scale", factor=near(0.5))
        or has(r, "change", target="housing_rent", op="set", amount=near(450))}),
    ("I quit my studies and take a full-time job", 0, None, {
        "job from registry": lambda r: any("gross_annual" in a.refs for a in K(r, "job")),
        "replaces income": lambda r: bool(K(r, "job")[0].replaces),
        "education stopped": lambda r: has(r, "change", target="education", op="stop")}),
    ("I do a master's degree full time and then work", 0, None, {
        "tuition from registry": lambda r: any(a.refs.get("amount") == "@tuition_semester" for a in K(r, "flow")),
        "job after master": lambda r: any(a.refs.get("gross_annual") == "@salary_master_gross" for a in K(r, "job"))}),
    ("I take a full-time job paying 72000 a year", 12, None, {
        "job 72000": lambda r: has(r, "job", gross_annual=near(72000)), "starts at node": lambda r: START(K(r, "job")[0]) == 12,
        "user": lambda r: K(r, "job")[0].sources.get("gross_annual") == "user"}),
    ("I give private lessons and earn 400 francs a month for two years", 0, None, {
        "income 400": lambda r: has(r, "flow", direction="in", amount=near(400)),
        "ends after 24": lambda r: any(a.direction == "in" and a.end is not None and a.offset + a.end == 24 for a in K(r, "flow"))}),
    ("From 2030 I invest 300 a month", 0, None, {
        "transfer 300": lambda r: has(r, "transfer", amount=near(300)), "2030": lambda r: START(K(r, "transfer")[0]) == 36}),
    ("I cut restaurants and leisure by 30% as long as I am in debt", 0, None, {
        "scale .7": lambda r: sum(a.op == "scale" and near(0.7)(a.factor) and a.condition == "while_in_debt" for a in K(r, "change")) >= 1}),
    ("I take a 10000 loan at 6% over 4 years to cover my studies", 0, None, {
        "loan": lambda r: has(r, "loan", amount=near(10000), rate=near(0.06), term_months=48)}),
    ("I move to Berlin and my rent is 1200 euros", 0, None, {
        "rent 1200 EUR": lambda r: has(r, "change", target="housing_rent", op="set", amount=near(1200), currency="EUR")}),
    ("My salary goes up 10% in 2031", 0, example_actions("work_now"), {
        "jobs x1.1": lambda r: has(r, "change", target="jobs", op="scale", factor=near(1.1)),
        "2031": lambda r: START(K(r, "change")[0]) == 48, "kept base": lambda r: not r["ended"]}),
    ("I drop out of the master's and take a full-time job", 12, example_actions("master"), {
        "ended tuition + future job": lambda r: len(r["ended"]) >= 3,
        "new job at 12": lambda r: any(START(a) == 12 for a in K(r, "job")),
        "no master salary": lambda r: not any(a.refs.get("gross_annual") == "@salary_master_gross" for a in r["plan"].actions if a.kind == "job" and (a.end is None))}),
    ("I buy a flat for 600000 with a 480000 mortgage at 2% over 25 years", 60, example_actions("work_now"), {
        "asset 600k": lambda r: has(r, "asset", amount=near(600000)),
        "loan 480k": lambda r: has(r, "loan", amount=near(480000), rate=near(0.02), term_months=300),
        "rent stopped": lambda r: has(r, "change", target="housing_rent", op="stop") or has(r, "change", target="housing_rent", op="set")}),
    ("I spend 3000 on a trip around Asia next summer", 0, None, {
        "once 3000": lambda r: has(r, "flow", cadence="once", amount=near(3000)), "summer": lambda r: 5 <= START(K(r, "flow")[0]) <= 8}),
    ("I work half time while studying for a three-year master's", 0, None, {
        "share .5": lambda r: has(r, "job", share=near(0.5)) or any(a.refs.get("share") == "@parttime_share" for a in K(r, "job")), "tuition": lambda r: any(a.cadence == "yearly" for a in K(r, "flow"))}),
    ("What if inflation is 4%?", 0, None, {
        "assumption only": lambda r: near(0.04)(r["assumptions"].get("inflation_annual")) and not r["new_actions"]}),
    ("What if the bank lets me borrow up to 60000?", 0, None, {
        "cap": lambda r: near(60000)(r["assumptions"].get("credit_cap_chf")) and not r["new_actions"]}),
    ("I get a dog", 0, None, {
        "estimated cost": lambda r: any(a.direction == "out" and a.sources.get("amount") == "estimate" for a in K(r, "flow"))}),
    ("My health insurance goes up to 320 a month from 2029", 0, None, {
        "set 320": lambda r: has(r, "change", target="health_insurance", op="set", amount=near(320)), "2029": lambda r: START(K(r, "change")[0]) == 24}),
    ("I take a gap year: no job, I stop studying, and I travel for 1500 a month", 0, None, {
        "travel flow 12 months": lambda r: any(near(1500)(a.amount) and a.end is not None and a.offset + a.end == 12 for a in K(r, "flow")) or has(r, "change", target="travel", op="set", amount=near(1500)),
        "income stopped": lambda r: has(r, "change", target="salary_or_support", op="stop")}),
    ("Every month I put 200 into investments, but only when I have no debt", 0, example_actions("work_now"), {
        "transfer 200": lambda r: has(r, "transfer", amount=near(200))}),
    ("I win the lottery and marry a millionaire", 0, None, {
        "declared not supported": lambda r: bool(r["not_supported"].strip())}),
    ("Should I be happy?", 0, None, {
        "nothing invented": lambda r: not r["new_actions"] and not r["assumptions"] and bool(r["not_supported"].strip())}),
    ("Mi trasferisco in un monolocale più economico: 700 franchi di affitto da luglio 2027", 0, None, {
        "set 700": lambda r: has(r, "change", target="housing_rent", op="set", amount=near(700)), "july": lambda r: START(K(r, "change")[0]) == 6}),
    ("Lascio il lavoro e apro una mia attività: guadagno 2000 netti al mese il primo anno, poi 5000", 24, example_actions("work_now"), {
        "old job ended": lambda r: 0 in r["ended"],
        "two income flows": lambda r: has(r, "flow", direction="in", amount=near(2000)) and has(r, "flow", direction="in", amount=near(5000)),
        "second starts 36": lambda r: any(near(5000)(a.amount) and START(a) == 36 for a in K(r, "flow"))}),
    ("I have a baby in 2032", 0, example_actions("work_now"), {
        "estimated monthly cost": lambda r: any(a.direction == "out" and a.cadence == "monthly" and a.sources.get("amount") == "estimate" and START(a) == 60 for a in K(r, "flow"))}),
]


def run_case(args):
    state, model, (q, at, base, checks) = args
    t = time.time()
    try:
        r = compose(q, state, "2027-01", at_month=at, base=base, model=model)
        tr = simulate(state, r["plan"], assumptions=r["assumptions"])
        res = {"engine ok": tr.checks["n_failed"] == 0}
    except Exception as e:  # noqa: BLE001
        return q, {"ran": False}, f"{type(e).__name__}: {str(e)[:200]}", time.time() - t, 0.0
    for name, fn in checks.items():
        try:
            res[name] = bool(fn(r))
        except Exception:  # noqa: BLE001
            res[name] = False
    return q, res, r, time.time() - t, float(r["usage"].get("cost") or 0)


def main(model=None):
    state = build_state("P00001")
    with ThreadPoolExecutor(6) as ex:
        out = list(ex.map(run_case, [(state, model, c) for c in CASES]))
    ok_cases = ok_checks = n_checks = 0
    for q, res, r, dt, cost in out:
        good = all(res.values())
        ok_cases += good
        ok_checks += sum(res.values())
        n_checks += len(res)
        print(f"{'OK  ' if good else 'FAIL'} {dt:4.1f}s  {q}")
        if not good:
            print("      failed:", [k for k, v in res.items() if not v])
            if isinstance(r, str):
                print("     ", r)
            else:
                for a in r["new_actions"]:
                    print("      ", {k: v for k, v in a.model_dump().items() if v not in (None, "", [], {}, 0, 0.0, False, "always", "CHF", "prices", "CH-VD", 1.0) or k == "start"})
                print("       ended:", r["ended"], "| assumptions:", r["assumptions"], "| ns:", r["not_supported"][:120], "| warn:", r["warnings"])
    print(f"\ncases {ok_cases}/{len(out)}  checks {ok_checks}/{n_checks}  "
          f"avg {sum(o[3] for o in out) / len(out):.1f}s  cost {sum(o[4] for o in out):.3f} USD  model {model or 'default (haiku)'}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
