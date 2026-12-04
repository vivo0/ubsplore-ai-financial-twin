"""Grounded explanation anchored strictly to engine-computed facts.

The engine produces a numbered fact table (F1, F2, ...). The LLM writes prose using ONLY {{F#}}
placeholders; deterministic code rejects ANY raw digit outside {{F#}} and substitutes verified values.
Includes a thread-safe bilingual fact builder, a deterministic offline fallback, and a plain-language
financial concept glossary for non-finance users.
"""
from __future__ import annotations

import re

from .llm import LLMError, call_json

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["text"],
          "properties": {"text": {"type": "string"}}}
PLACEHOLDER = re.compile(r"\{\{(F\d+)\}\}")

SYSTEM = """You explain a personal financial simulation clearly to a non-finance user.
Write ONLY in the mandatory response language indicated in the prompt.

You receive a question and a table of FACTS computed by the deterministic engine, each with a code.
Strict rules:
- NEVER write any digit (0-9) anywhere in your text. Every number, amount, date, rate, or count must be
  inserted with its double-brace code, e.g. {{F3}}. Use ONLY codes present in the table.
- Each code already includes its unit (CHF, years, %) or date: do not repeat the unit after the code.
- Do not calculate or estimate any value not present in the table.
- Do not give financial advice or declare one option "the best / right answer": explain trade-offs and conditions.
- If a plan is unsustainable, state that clearly.
- End with one short sentence reminding the user that these are conditional simulations using synthetic data
  for the UBS challenge — not forecasts or financial advice.
- Maximum six sentences. Plain paragraphs only, no bullet lists or headers."""

MESI = ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre",
        "ottobre", "novembre", "dicembre"]
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December"]

DISCLAIMER = {
    "en": "These are conditional simulations using synthetic data for the UBS challenge — for exploration only, not forecasts or financial advice.",
    "it": "Queste sono simulazioni condizionali su dati sintetici usati per la challenge UBS — solo a scopo esplorativo, non previsioni ne consulenza finanziaria.",
}

_GLOSSARY = [
    (("inflation", "inflazione", "purchasing power", "potere d'acquisto", "real chf"), {
        "en": (
            "Inflation is the gradual rise in general prices over time, which means the same CHF amount buys less in the future. "
            "In this simulator, recurring living expenses grow with the inflation assumption, and we show both nominal CHF and real CHF "
            "(adjusted back to starting purchasing power). " + DISCLAIMER["en"]
        ),
        "it": (
            "L'inflazione e l'aumento graduale dei prezzi nel tempo, per cui la stessa cifra in CHF compra meno in futuro. "
            "Nel simulatore le spese ricorrenti crescono con l'ipotesi di inflazione e mostriamo sia i CHF nominali sia i CHF reali "
            "(riportati al potere d'acquisto iniziale). " + DISCLAIMER["it"]
        ),
    }),
    (("net worth", "patrimonio netto", "liquidity", "liquidita"), {
        "en": (
            "Net worth equals total assets (cash, investments, pension, property/assets) minus all debts, whereas liquidity is the money "
            "available immediately to pay bills. Moving money from cash into investments lowers liquidity without lowering net worth, "
            "and a plan can have positive long-term net worth while still running out of cash mid-way. " + DISCLAIMER["en"]
        ),
        "it": (
            "Il patrimonio netto e uguale agli attivi totali (liquidita, investimenti, previdenza, beni) meno tutti i debiti, mentre la "
            "liquidita e il denaro subito disponibile per pagare le spese. Spostare denaro da cassa a investimenti riduce la liquidita "
            "senza ridurre il patrimonio netto. " + DISCLAIMER["it"]
        ),
    }),
    (("break-even", "breakeven", "pareggio"), {
        "en": (
            "Break-even is the exact assumption threshold where two alternative life paths end at the same financial outcome — for example, "
            "the minimum post-master's salary premium needed for doing a Master's to catch up with starting work immediately. "
            "Above that threshold one path finishes higher; below it the other does, without declaring either choice universally right. " + DISCLAIMER["en"]
        ),
        "it": (
            "Il punto di pareggio (break-even) e la soglia di un'ipotesi in cui due scelte alternative arrivano allo stesso risultato finale, "
            "per esempio il vantaggio salariale minimo del master necessario per raggiungere chi inizia subito a lavorare. " + DISCLAIMER["it"]
        ),
    }),
    (("dsr", "debt-service", "debt service", "rapporto debito"), {
        "en": (
            "The Debt-Service Ratio (DSR) compares mandatory monthly debt payments (interest plus scheduled loan principal) against monthly net income. "
            "When DSR exceeds the model's threshold or income drops to zero while debt payments remain active, the simulator flags a constraint breach. " + DISCLAIMER["en"]
        ),
        "it": (
            "Il Debt-Service Ratio (DSR) confronta le rate mensili obbligatorie del debito (interessi piu capitale) con il reddito netto mensile. "
            "Se il rapporto supera la soglia impostata o il reddito scende a zero con rate attive, il simulatore segnala una violazione di vincolo. " + DISCLAIMER["it"]
        ),
    }),
]


def explain_concept(question: str, lang: str = "en") -> str | None:
    """Return a plain-language explanation for conceptual/jargon questions, or None if not a concept query."""
    q = question.lower().strip()
    is_conceptual = any(k in q for k in ("what is", "explain", "meaning of", "difference between", "cos'e", "cosa e", "spiegami", "differenza tra"))
    if not is_conceptual:
        return None
    # A question about the person's own situation or a what-if is a simulation request, never a glossary entry.
    words = set(re.findall(r"[a-zà-ù']+", q))
    if len(words) > 12 or words & {"if", "se", "my", "i", "me", "io", "mio", "mia", "miei", "mie", "happens", "happen",
                                   "succede", "buy", "compro", "master", "master's", "job", "work", "working", "lavoro"}:
        return None
    for keywords, text_by_lang in _GLOSSARY:
        if any(kw in q for kw in keywords):
            return text_by_lang["en" if lang == "en" else "it"]
    return None


def chf(v) -> str:
    return "n/a" if v is None else f"{v:,.0f} CHF".replace(",", "'")


def mese(ym: str, lang: str = "it") -> str:
    names = MONTHS if lang == "en" else MESI
    return f"{names[int(ym[5:7]) - 1]} {ym[:4]}"


def build_facts(compare: dict, extra: list[tuple[str, str]] | None = None, lang: str = "it") -> tuple[list[dict], list[str]]:
    """Thread-safe numbered fact table (verified engine values) and qualitative notes."""
    en = (lang == "en")
    facts: list[dict] = []
    notes: list[str] = []

    def add(label: str, value: str) -> str:
        facts.append({"id": f"F{len(facts) + 1}", "label": label, "value": value})
        return facts[-1]["id"]

    add("Simulation horizon" if en else "Durata della simulazione",
        f"{compare['horizon'] // 12} {'years' if en else 'anni'}")
    for p in compare["plans"]:
        n, k, s = p["plan_name"], p["kpis"], p["series"]
        add(f"[{n}] closing net worth (nominal)" if en else f"[{n}] patrimonio netto alla fine", chf(k["closing_net_worth"]))
        if k.get("closing_net_worth_real") is not None:
            add(f"[{n}] closing net worth (real, starting purchasing power)" if en else f"[{n}] patrimonio netto reale", chf(k["closing_net_worth_real"]))
        add(f"[{n}] lowest liquid wealth" if en else f"[{n}] punto piu basso della ricchezza liquida", chf(k["min_liquid_wealth"]))
        add(f"[{n}] peak debt" if en else f"[{n}] debito massimo", chf(k["max_debt"]))
        if k.get("max_shortfall", 0):
            add(f"[{n}] maximum unfunded cash shortfall" if en else f"[{n}] ammanco massimo di cassa", chf(k["max_shortfall"]))
        add(f"[{n}] total interest paid" if en else f"[{n}] interessi pagati in totale", chf(k["total_interest_paid"]))
        if k["debt_free_month_index"] is not None:
            add(f"[{n}] debt-free month" if en else f"[{n}] mese in cui il debito e estinto",
                mese(s["month"][int(k["debt_free_month_index"])], lang))
        else:
            notes.append(f"[{n}] debt is never fully repaid during the horizon." if en
                         else f"[{n}] il debito non viene mai estinto nel periodo simulato.")
        if p["sustainable"]:
            notes.append(f"[{n}] is sustainable: the credit cap is never breached." if en
                         else f"[{n}] e sostenibile: il tetto di credito non viene mai superato.")
        else:
            f = add(f"[{n}] month credit cap is breached" if en else f"[{n}] mese in cui il tetto di credito viene superato",
                    mese(p["unsustainable_from"], lang))
            notes.append(f"[{n}] is NOT sustainable: the credit cap is breached in {{{{{f}}}}}." if en
                         else f"[{n}] NON e sostenibile: il tetto di credito viene superato (mese: {{{{{f}}}}}).")
        for g in p["goal_status"]:
            # A personal goal's amount is our translation of the user's words: it is never shown.
            hidden = g.get("provenance") == "assumption"
            t = None if hidden else add(f"[{n}] goal '{g['name']}' target amount" if en
                                        else f"[{n}] obiettivo '{g['name']}': importo", chf(g["target_chf"]))
            d = add(f"[{n}] goal '{g['name']}' target date" if en else f"[{n}] obiettivo '{g['name']}': scadenza", mese(g["target_month"], lang))
            span = (f"by {{{{{d}}}}}" if en else f"entro {{{{{d}}}}}") if hidden else (
                f"{{{{{t}}}}} by {{{{{d}}}}}" if en else f"{{{{{t}}}}} entro {{{{{d}}}}}")
            if not p["sustainable"]:
                notes.append(f"[{n}] goal '{g['name']}' ({span}): not sustainably reached because the credit cap is breached." if en
                             else f"[{n}] obiettivo '{g['name']}' ({span}): non raggiunto in modo sostenibile (tetto di credito superato).")
            elif g["reached_in_time"]:
                notes.append(f"[{n}] goal '{g['name']}' ({span}): reached on time." if en
                             else f"[{n}] obiettivo '{g['name']}' ({span}): raggiunto in tempo.")
            elif g["first_reached_month"]:
                r = add(f"[{n}] goal '{g['name']}' month reached" if en else f"[{n}] obiettivo '{g['name']}': mese in cui viene raggiunto",
                        mese(g["first_reached_month"], lang))
                notes.append(f"[{n}] goal '{g['name']}' ({span}): reached late in {{{{{r}}}}}." if en
                             else f"[{n}] obiettivo '{g['name']}' ({span}): in ritardo, raggiunto in {{{{{r}}}}}.")
            else:
                notes.append(f"[{n}] goal '{g['name']}' ({span}): not reached within the horizon." if en
                             else f"[{n}] obiettivo '{g['name']}' ({span}): mai raggiunto nel periodo.")
    base = compare["plans"][0]
    for p in compare["plans"][1:]:
        add(f"Final net worth difference: [{p['plan_name']}] minus [{base['plan_name']}]" if en
            else f"Differenza di patrimonio finale: [{p['plan_name']}] meno [{base['plan_name']}]",
            chf(p["kpis"]["closing_net_worth"] - base["kpis"]["closing_net_worth"]))
    for label, value in extra or []:
        add(label, value)
    return facts, notes


def deterministic_explain(compare: dict, facts: list[dict], notes: list[str] | None = None, lang: str = "en") -> dict:
    """Deterministic [CODE] fallback explanation when LLM is unavailable or fails grounding."""
    en = (lang == "en")
    ids = {f["id"]: f["value"] for f in facts}
    plans = compare["plans"]
    base = plans[0]
    alt = plans[-1]
    parts: list[str] = []
    if len(plans) == 1:
        parts.append(
            f"Under '{alt['plan_name']}', closing nominal net worth is {chf(alt['kpis']['closing_net_worth'])} "
            f"(real: {chf(alt['kpis'].get('closing_net_worth_real'))}), with lowest liquid wealth of {chf(alt['kpis']['min_liquid_wealth'])}."
            if en else
            f"Nel piano '{alt['plan_name']}', il patrimonio netto finale e {chf(alt['kpis']['closing_net_worth'])} "
            f"(reale: {chf(alt['kpis'].get('closing_net_worth_real'))}), con liquidita minima di {chf(alt['kpis']['min_liquid_wealth'])}."
        )
    else:
        diff = alt["kpis"]["closing_net_worth"] - base["kpis"]["closing_net_worth"]
        sign = "+" if diff >= 0 else ""
        parts.append(
            f"Comparing '{alt['plan_name']}' against '{base['plan_name']}' over {compare['horizon'] // 12} years: "
            f"closing nominal net worth is {chf(alt['kpis']['closing_net_worth'])} vs {chf(base['kpis']['closing_net_worth'])} "
            f"({sign}{chf(diff)}; real net worth: {chf(alt['kpis'].get('closing_net_worth_real'))})."
            if en else
            f"Confronto '{alt['plan_name']}' rispetto a '{base['plan_name']}' su {compare['horizon'] // 12} anni: "
            f"patrimonio netto finale {chf(alt['kpis']['closing_net_worth'])} contro {chf(base['kpis']['closing_net_worth'])} "
            f"({sign}{chf(diff)}; patrimonio reale: {chf(alt['kpis'].get('closing_net_worth_real'))})."
        )
        parts.append(
            f"Lowest liquid wealth is {chf(alt['kpis']['min_liquid_wealth'])} with peak debt of {chf(alt['kpis']['max_debt'])}."
            if en else
            f"La ricchezza liquida minima e {chf(alt['kpis']['min_liquid_wealth'])} con debito massimo di {chf(alt['kpis']['max_debt'])}."
        )
    if not alt["sustainable"]:
        parts.append(
            f"Constraint alert: '{alt['plan_name']}' breaches the credit cap in {mese(alt['unsustainable_from'], lang)} "
            f"(max unfunded shortfall: {chf(alt['kpis'].get('max_shortfall'))})."
            if en else
            f"Attenzione vincoli: '{alt['plan_name']}' supera il tetto di credito a {mese(alt['unsustainable_from'], lang)} "
            f"(ammanco massimo: {chf(alt['kpis'].get('max_shortfall'))})."
        )
    parts.append(DISCLAIMER["en" if en else "it"])
    text = " ".join(parts)
    return {
        "text": text,
        "template": text,
        "facts_used": list(ids.keys())[:6],
        "attempts": 0,
        "mode": "deterministic_fallback",
        "usage": {},
    }


def explain(question: str, facts: list[dict], notes: list[str] | None = None, model: str | None = None,
            lang: str = "it") -> dict:
    table = "\n".join(f"{f['id']} | {f['label']} | {f['value']}" for f in facts)
    ids = {f["id"]: f["value"] for f in facts}
    from .llm import language_name
    language = language_name(lang)
    user = f"MANDATORY RESPONSE LANGUAGE: {language}\n\nQUESTION: {question}\n\nFACTS:\n{table}\n\nNOTES:\n" + "\n".join(notes or [])
    problems: list[str] = []
    usage: dict = {}
    for attempt in range(2):
        raw, usage = call_json(SYSTEM, user + ("\n\nFIX THESE VIOLATIONS: " + "; ".join(problems) if problems else ""),
                               SCHEMA, "spiegazione", model=model, max_tokens=700)
        text = raw["text"]
        used = PLACEHOLDER.findall(text)
        problems = []
        if unknown := sorted(set(used) - set(ids)):
            problems.append(f"unknown fact codes: {unknown}")
        # Strict grounding: reject EVERY raw digit (0-9) written outside {{F#}} placeholders (no >12 loophole!)
        stripped = PLACEHOLDER.sub("", text)
        wrote = sorted(set(re.findall(r"\d+", stripped)))
        if wrote:
            problems.append(f"raw digits written outside fact codes ({', '.join(wrote)}): replace EVERY number with {{{{F#}}}}")
        if not problems:
            return {"text": PLACEHOLDER.sub(lambda m: ids[m.group(1)], text), "template": text,
                    "facts_used": sorted(set(used), key=lambda x: int(x[1:])), "attempts": attempt + 1,
                    "mode": "llm_grounded", "usage": usage}
    raise LLMError("Model violated strict numeric grounding: " + "; ".join(problems))
