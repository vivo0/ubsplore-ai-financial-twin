"""Compositore: una frase in linguaggio naturale diventa una lista di azioni nel linguaggio del motore.

Il modello non sceglie da un menu e non calcola: compone azioni (flow, job, change, transfer, loan,
asset). Ogni numero dichiara da dove viene: detto dalla persona, preso dal registro delle ipotesi,
oppure stimato dal modello (e allora viene mostrato come stima da correggere). Il codice controlla
la forma e i limiti di plausibilita prima che il motore calcoli qualcosa.
"""
from __future__ import annotations

import json
import uuid

from contracts.models import Action, Goal, Plan, TwinState
from engine.language import validate
from engine.registry import assumptions_registry, examples
from . import limits as limits_ai
from .llm import call_json, language_name

N = ["number", "null"]
REF_FIELDS = ["amount", "gross_annual", "growth_real", "factor", "share", "rate", "start", "end", "term_months",
              "purchase_cost_rate", "upkeep_rate"]
ACTION = {
    "type": "object", "additionalProperties": False,
    "required": ["kind", "label", "start_month", "end_month", "condition", "amount", "currency", "direction", "cadence",
                 "months_of_year", "index", "category", "essential", "target", "op", "factor", "gross_annual", "share",
                 "growth_real", "tax_region", "replaces_current_income", "job_secured", "rate", "term_months", "amortization",
                 "rate_basis", "purchase_cost_rate", "upkeep_rate", "refs", "number_source"],
    "properties": {
        "kind": {"type": "string", "enum": ["flow", "job", "change", "transfer", "loan", "asset"]},
        "label": {"type": "string"},
        "start_month": {"type": "integer"}, "end_month": {"type": ["integer", "null"]},
        "condition": {"type": "string", "enum": ["always", "while_in_debt", "while_debt_free", "while_unemployed"]},
        "amount": {"type": N}, "currency": {"type": "string", "enum": ["CHF", "EUR", "USD", "GBP"]},
        "direction": {"type": "string", "enum": ["in", "out"]},
        "cadence": {"type": "string", "enum": ["monthly", "yearly", "once"]},
        "months_of_year": {"type": "array", "items": {"type": "integer"}},
        "index": {"type": "string", "enum": ["prices", "wages", "none"]},
        "category": {"type": "string"}, "essential": {"type": "boolean"},
        "target": {"type": "string"}, "op": {"type": "string", "enum": ["none", "scale", "set", "stop"]},
        "factor": {"type": N}, "gross_annual": {"type": N}, "share": {"type": N}, "growth_real": {"type": N},
        "tax_region": {"type": "string", "enum": ["CH-VD", "DE-flat"]},
        "replaces_current_income": {"type": "boolean"},
        "job_secured": {"type": "boolean"},
        "rate": {"type": N}, "term_months": {"type": ["integer", "null"]},
        "amortization": {"type": "string", "enum": ["annuity", "linear", "interest_only"]},
        "rate_basis": {"type": "string", "enum": ["fixed", "short_rate_plus"]},
        "purchase_cost_rate": {"type": N}, "upkeep_rate": {"type": N},
        "refs": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["field", "key"],
            "properties": {"field": {"type": "string", "enum": REF_FIELDS}, "key": {"type": "string"}}}},
        "number_source": {"type": "string", "enum": ["user", "registry", "estimate", "none"]},
    },
}
SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["plan_name", "understood_as", "city", "actions", "goals", "limits", "end_previous", "assumptions", "not_supported"],
    "properties": {
        "plan_name": {"type": "string"}, "understood_as": {"type": "string"}, "city": {"type": "string"},
        "actions": {"type": "array", "items": ACTION},
        "goals": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["name", "low_chf", "high_chf", "month"],
            "properties": {"name": {"type": "string"}, "low_chf": {"type": "number"}, "high_chf": {"type": "number"},
                           "month": {"type": "integer"}}}},
        "limits": {"type": "array", "items": limits_ai.ITEM},
        "end_previous": {"type": "array", "items": {"type": "integer"}},
        "assumptions": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["key", "value"],
            "properties": {"key": {"type": "string"}, "value": {"type": "number"}}}},
        "not_supported": {"type": "string"},
    },
}
_MAIN = {"flow": "amount", "job": "gross_annual", "change": None, "transfer": "amount", "loan": "amount", "asset": "amount"}


def to_llm(a: Action) -> dict:
    """Un'azione nel formato che il modello legge e scrive (usato per gli esempi e per i rami esistenti)."""
    main = _MAIN[a.kind] or ("amount" if a.op == "set" else "factor")
    return {"kind": a.kind, "label": a.label, "start_month": a.offset + a.start,
            "end_month": None if a.end is None else a.offset + a.end, "condition": a.condition, "amount": a.amount,
            "currency": a.currency, "direction": a.direction, "cadence": a.cadence, "months_of_year": a.months,
            "index": a.index, "category": a.category or "", "essential": a.essential, "target": a.target or "",
            "op": a.op or "none", "factor": a.factor, "gross_annual": a.gross_annual, "share": a.share,
            "growth_real": a.growth_real, "tax_region": a.tax_region, "replaces_current_income": bool(a.replaces),
            "job_secured": a.secured,
            "rate": a.rate, "term_months": a.term_months, "amortization": a.amortization, "rate_basis": a.rate_basis,
            "purchase_cost_rate": a.purchase_cost_rate, "upkeep_rate": a.upkeep_rate,
            "refs": [{"field": f, "key": k.lstrip("@")} for f, k in a.refs.items()],
            "number_source": "registry" if main in a.refs else a.sources.get(main, "user")}


def from_llm(d: dict, income_categories: list[str], at_month: int) -> Action:
    refs = {r["field"]: "@" + r["key"].lstrip("@") for r in d["refs"]}
    main = _MAIN[d["kind"]] or ("amount" if d["op"] == "set" else "factor")
    sources = {f: "registry" for f in refs}
    if main not in refs and d["number_source"] in ("user", "estimate"):
        sources[main] = d["number_source"]
    # Also flag secondary estimated numeric fields when number_source == "estimate"
    if d["number_source"] == "estimate":
        for sec in ("rate", "term_months", "share", "growth_real"):
            if sec not in refs and d.get(sec) not in (None, 0, 0.0, 1, 1.0):
                sources[sec] = "estimate"
    start, offset = int(d["start_month"]), 0
    if "start" in refs or "end" in refs:                  # tempi presi dal registro: relativi al mese del bivio
        start, offset = 0, at_month
    return Action(
        kind=d["kind"], label=d["label"][:60], start=start, offset=offset,
        end=None if d["end_month"] is None or "end" in refs else int(d["end_month"]),
        condition=d["condition"], amount=None if d["amount"] is None else abs(d["amount"]), currency=d["currency"],
        direction=d["direction"], cadence=d["cadence"], months=d["months_of_year"], index=d["index"],
        category=d["category"] or None, essential=d["essential"], target=d["target"] or None,
        op=None if d["op"] == "none" else d["op"], factor=d["factor"], gross_annual=d["gross_annual"],
        share=d["share"] if d["share"] else 1.0, growth_real=d["growth_real"] or 0.0, tax_region=d["tax_region"],
        replaces=income_categories if d["replaces_current_income"] else [], secured=bool(d.get("job_secured")), rate=d["rate"],
        term_months=d["term_months"], amortization=d.get("amortization") or "annuity",
        rate_basis=d.get("rate_basis") or "fixed", purchase_cost_rate=d.get("purchase_cost_rate"),
        upkeep_rate=d.get("upkeep_rate"), refs=refs, sources=sources)


def _system(state: TwinState, start_month: str, at_month: int, base: list[Action]) -> str:
    reg = assumptions_registry()
    ass = "\n".join(f"- {a.key} = {a.value:g} [{a.min:g}..{a.max:g}] ({a.unit}) {a.note}"
                    for a in reg.values() if a.min is not None)
    ass += f"\n- salary_entry_gross = stipendio lordo annuo d'ingresso SENZA master (derivato: salary_master_gross x (1 - master_premium))"
    exp = "\n".join(f"- {x.category}: {x.monthly_chf:.0f} CHF/mese ({'essenziale' if x.essential else 'non essenziale'}, {x.kind})"
                    for x in state.expenses)
    inc = "\n".join(f"- {x.category}: {x.monthly_chf:.0f} CHF/mese netti" for x in state.income)
    ex = examples()
    shots = "\n".join(f'Richiesta: "{ex[k]["description"]}"\nactions: {json.dumps([to_llm(a) for a in ex[k]["actions"]], ensure_ascii=False)}'
                      for k in ("master", "abroad"))
    prev = ""
    if base:
        prev = ("\nLA PERSONA STA GIA SEGUENDO QUESTO PIANO (azioni numerate). Le tue azioni si AGGIUNGONO a queste.\n"
                "Se la nuova scelta ne interrompe alcune (es. lascia il master, cambia lavoro), metti i loro numeri in\n"
                f"end_previous: verranno chiuse al mese {at_month}.\n"
                "Se nel piano in corso c'e un lavoro (kind job), QUELLO e il lavoro attuale della persona: per metterlo "
                "in pausa per un periodo usa change target \"jobs\" op stop con start_month ed end_month (poi riprende "
                "da solo); per lasciarlo del tutto mettilo in end_previous. Un secondo lavoro aggiunto senza fermare il "
                "primo si SOMMA al primo.\n"
                + "\n".join(f"{i}. {json.dumps({k: v for k, v in to_llm(a).items() if v not in (None, '', [], 'none', False)}, ensure_ascii=False)}"
                            for i, a in enumerate(base)) + "\n")
    debts = "; ".join(f"{d.liability_id} ({d.liability_type}): {d.principal_chf:.0f} CHF al {100 * (d.annual_interest_rate or 0):.1f}%"
                      for d in state.buckets.debts) or "nessuno"
    if state.buckets.debts:
        debts += ('. Per estinguerne uno: change con target = il suo codice (o "debts" per tutti) e op stop: '
                  "il capitale esce dal conto a start_month. Non si possono modificare in altro modo.")
    y0 = int(start_month[:4])
    calendar = ", ".join(f"{y0 + i} = mese {12 * i}" for i in range(10))
    return f"""Traduci la richiesta di una persona nel linguaggio di un simulatore finanziario personale.
Non fai calcoli e non dai consigli: componi una lista di AZIONI. Il motore fa tutti i conti.

TEMPO: mensile. Mese 0 = {start_month}. La richiesta riguarda il mese {at_month}: usa start_month = {at_month} se la
persona non indica un altro momento ("tra un anno" = {at_month + 12}). end_month e escluso; null = per sempre.
Calendario (gennaio di ogni anno): {calendar}. "Nel 2029" senza mese = gennaio 2029.

LA PERSONA: {state.identity.age} anni, {state.identity.city}, situazione: {state.identity.employment_status},
famiglia: {state.identity.household_type}. Conto: {state.buckets.cash.value:.0f} CHF. Investimenti: {state.buckets.investments.value:.0f} CHF.
Debiti esistenti: {debts}
Se la persona e disoccupata o studente, le "entrate attuali" sono un sostegno o un lavoretto: un nuovo lavoro a tempo
pieno di norma le SOSTITUISCE (replaces_current_income = true), a meno che dica il contrario.
Se la persona dice che smette di lavorare o che resta senza lavoro ("no job", "anno sabbatico", "mi licenzio") e nel
piano in corso non c'e un lavoro, sono le ENTRATE ATTUALI a fermarsi: change con target = la loro categoria, op stop,
per il periodo indicato.
Entrate attuali:
{inc}
Spese attuali (categorie che puoi usare come target):
{exp}
{prev}
I 6 TIPI DI AZIONE (kind):
- flow: soldi che entrano (direction in, gia netti) o escono (out). cadence: monthly, once (una volta, a start_month),
  yearly (in months_of_year, es. [2,9]). amount sempre positivo. index: prices (cresce con l'inflazione), wages, none
  (importo fisso). category: nome breve in inglese snake_case. essential: vero se non si puo tagliare.
- job: lavoro dipendente. gross_annual = lordo annuo a tempo pieno, share = quota (0.5 = meta tempo), growth_real =
  crescita reale annua. Il MOTORE calcola trattenute, imposte, previdenza, ricerca e perdita del lavoro: non farlo tu.
  job_secured = true se la persona il posto lo HA GIA o lo da per certo ("new job", "I got/accept/start a job",
  "cambio lavoro", "mi assumono", un aumento, un part-time concordato): comincia alla data indicata, senza ricerca.
  job_secured = false se il lavoro va ancora cercato ("I look for a job", "dopo il master lavoro", "trovero un lavoro"):
  il motore aggiunge i mesi di ricerca. Nel dubbio, se da stipendio E luogo/datore precisi, e true.
  replaces_current_income = true se questo lavoro sostituisce le entrate attuali. tax_region DE-flat + currency EUR
  per un lavoro in Germania/zona euro.
- change: modifica una voce esistente. target = una categoria elencata sopra, oppure "*" (tutte le spese),
  "non_essential" (tutte le spese non essenziali), "jobs" (gli stipendi dei lavori creati con azioni job; le
  ENTRATE ATTUALI elencate sopra non sono "jobs": per fermarle o cambiarle usa la loro categoria come target).
  Una modifica a "jobs" vale solo per i lavori cominciati PRIMA di start_month della modifica: un nuovo lavoro
  che parte nello stesso mese (es. uno stage durante una pausa) non viene toccato.
  op: scale (factor: 0.8 = -20%),
  set (amount = nuovo importo mensile), stop.
- transfer: ogni mese sposta amount dalla liquidita agli investimenti (solo se non c'e debito).
  Con target = "from_pension" e invece un prelievo UNA TANTUM dalla previdenza (2o pilastro) verso il conto a
  start_month: amount = quanto prelevare (al massimo quello che c'e). Il simulatore applica da solo l'imposta sul prelievo.
- loan: prestito con rata. amount = capitale (entra in cassa a start_month), rate = tasso annuo (0.05), term_months.
  end_month = mese in cui il debito residuo viene estinto tutto in una volta (di solito null). Terminare con
  end_previous un prestito del piano di base significa estinguerlo adesso; terminare un asset significa venderlo adesso.
- asset: acquisto di un bene per amount (esce dalla cassa a start_month). rate = variazione annua del valore
  (auto -0.15, casa +0.01). end_month = mese di vendita, se c'e. Per comprare a credito: un asset + un loan.
  Campi del loan: amortization = "annuity" (rata costante, il caso normale), "linear" (quote di capitale uguali su
  term_months) o "interest_only" (si pagano solo gli interessi, il capitale resta); rate_basis = "fixed", oppure
  "short_rate_plus" se il tasso e variabile: allora rate e il MARGINE sopra il tasso a breve (SARON), non il tasso.
  Per le altre azioni: amortization "annuity", rate_basis "fixed".

CASA IN SVIZZERA CON IPOTECA ("compro casa da 800'000"): componila con questi mattoni, tutti a start_month:
- un asset per il prezzo (rate: ref home_value_growth; purchase_cost_rate: ref home_purchase_cost_rate; upkeep_rate:
  ref home_maintenance_rate). Spese d'acquisto e manutenzione le calcola il simulatore da queste quote: NON
  aggiungere flow per esse. Per gli altri beni purchase_cost_rate e upkeep_rate sono null;
- i fondi propri sono cio che NON e finanziato: se la persona non dice quanto mette, il 20% del prezzo
  (mortgage_min_equity_share). Se dice di usare la previdenza: un transfer from_pension, al massimo il 10% del prezzo;
- ipoteca di primo rango: loan interest_only fino a 2/3 del prezzo (mortgage_first_rank_share), term_months 360;
- ipoteca di secondo rango per il resto del debito: loan linear, term_months ref mortgage_amortization_months;
- tasso: quello detto dalla persona (rate_basis fixed); se dice SARON o variabile, rate_basis short_rate_plus con
  rate ref mortgage_spread_saron; se non dice nulla, stima un tasso fisso realistico (number_source estimate);
- se la persona paga un affitto e va a vivere nella casa: change stop sull'affitto.
Gli importi dei loan sono quote del prezzo detto dalla persona: number_source "user".
condition: always, oppure while_in_debt / while_debt_free / while_unemployed per regole del tipo "finche ho debiti...".
Per i campi che non servono a quel kind usa null, "" , [] , "none", false, share 1.

DA DOVE VENGONO I NUMERI (regola piu importante):
1. Se la persona dice un numero, usalo: number_source = "user".
2. Altrimenti, se esiste nel registro qui sotto, NON scrivere il numero: metti null nel campo e aggiungi in refs
   {{"field": campo, "key": chiave}}: number_source = "registry". Vale anche per start, end, term_months.
3. Solo se non c'e ne l'uno ne l'altro, stima un valore prudente e realistico per la Svizzera: number_source =
   "estimate". SCRIVI il numero stimato nel campo (mai null): sara mostrato alla persona come stima da correggere.
   Una stima non e un motivo per usare not_supported.
COME COMPORRE: una scelta di vita quasi mai e una sola azione. Prima di rispondere chiediti, per quella scelta:
a) cosa COMINCIA (nuove entrate, nuove spese ricorrenti che ne derivano: mantenimento, assicurazione, costi di
   proprieta... se la persona non le quantifica, stimale e marcale "estimate". Un bene che si usa ha quasi
   sempre costi ricorrenti: un veicolo ha assicurazione, carburante e manutenzione; una casa ha spese e manutenzione);
b) cosa FINISCE o cambia tra le voci attuali (un'entrata che si perde, una spesa che non ha piu senso: chi compra
   la casa in cui vive non paga piu l'affitto, chi smette di lavorare perde l'entrata attuale);
c) QUANTO DURA: tutto cio che e temporaneo ("per un anno", "durante gli studi") deve avere end_month.
Componi tutte le azioni che servono e nessuna che la richiesta non implica. Se un aspetto importante resta
ambiguo (es. si trasferisce ma non dice se cambia lavoro), non inventarlo: lascia invariato e dillo in understood_as.
UN FATTO GIA VERO SULLO STIPENDIO ("now I earn 150k", "ora guadagno 90 mila", "adesso prendo...") non e ambiguo:
e un lavoro (kind job) che la persona HA GIA da start_month = {at_month}: gross_annual = la cifra detta,
job_secured = true, replaces_current_income = true; se nel piano in corso c'e gia un lavoro, mettilo in end_previous.
Non rifiutarlo perche e diverso dallo stipendio del piano: e il nuovo stipendio.

OBIETTIVI (goals): un DESIDERIO da raggiungere in futuro ("I want to start a business", "vorrei comprare casa",
"my dream is...", "sto mettendo da parte per...") NON e un'azione e NON va in not_supported: va in goals. Non
servono costi, ricavi o dettagli: il simulatore controlla solo quando la persona avra messo da parte abbastanza.
Diventa un'azione solo se la persona dice che lo FA a una data precisa E ne da gli importi. Per ogni obiettivo:
- name: l'obiettivo con le parole e nella lingua della persona, poche parole, senza importi o date che non ha scritto.
- low_chf e high_chf: intervallo dei risparmi liquidi in CHF (conto piu investimenti, previdenza esclusa) che servono
  per permetterselo: low_chf una versione modesta, high_chf una comoda. Se la persona dice una cifra, usala per
  entrambi. Altrimenti stima valori realistici per la Svizzera: i soldi necessari all'inizio, non il prezzo intero
  di cio che di norma si finanzia (per una casa l'anticipo e le spese d'acquisto).
- month: mese (stessa numerazione di start_month, massimo 119) entro cui vorrebbe riuscirci; se non lo dice,
  scegline uno realistico per quel tipo di obiettivo.
Una richiesta puo contenere sia obiettivi sia azioni: componi entrambi.

I prestiti (loan) hanno il tasso che dice la persona: non c'entrano con il tetto e il tasso del credito in conto.

REGISTRO DELLE IPOTESI (chiave = valore [min..max] (unita) nota):
{ass}

ESEMPI DI COMPOSIZIONE (start_month relativo a 0):
{shots}

CAMPI DELLA RISPOSTA:
- actions: le azioni. Lista vuota se la richiesta cambia solo un'ipotesi o non e rappresentabile.
- assumptions: solo ipotesi del registro che la richiesta cambia in modo esplicito e che valgono per tutto il mondo
  simulato (inflazione, tetto di credito, tasso...), nell'unita del registro (3% = 0.03).
- goals: gli obiettivi dichiarati nella richiesta (vedi OBIETTIVI). Lista vuota se non ce ne sono.
- limits: i LIMITI che la persona si da, cioe qualcosa che NON vuole che succeda lungo il percorso ("non voglio mai
  scendere sotto 5'000", "niente nuovi debiti"). Non e un'azione, non e un obiettivo e non va in not_supported: il
  simulatore lo verifica soltanto, senza cambiare il piano. Per ognuno: name = il limite con le parole e nella lingua
  della persona; kind e threshold = la misura che lo esprime, con la cifra detta dalla persona (mai inventata):
{limits_ai.MEASURES}
  Lista vuota se non ce ne sono.
- end_previous: numeri delle azioni del piano gia in corso da chiudere (vuoto se non c'e un piano in corso).
- understood_as: una o due frasi semplici, rivolte alla persona ("you"/"tu"), che dicono come hai interpretato la
  richiesta, senza risultati calcolati. Usa date ("from January 2029"), mai numeri di mese ("month 24").
- not_supported: "" se tutto e rappresentabile; altrimenti quale parte non lo e (es. matrimonio, figli come persone
  a carico nelle imposte, eredita incerte). Non forzare cio che il linguaggio non sa dire.
- city: solo se con questa scelta la persona va a VIVERE in un'altra citta, il nome di quella citta (es. "Berlin");
  altrimenti "". Un viaggio, un semestre o un lavoro da remoto non cambiano la citta.
- plan_name: nome breve (max 5 parole)."""


def compose(question: str, state: TwinState, start_month: str, at_month: int = 0, base: list[Action] | None = None,
            model: str | None = None, lang: str = "en", horizon: int = 120,
            active_assumptions: dict[str, float] | None = None, base_goals: list[Goal] | None = None,
            base_limits: list | None = None) -> dict:
    base = list(base or [])
    base_goals = list(base_goals or [])
    language = language_name(lang)
    user = (f"LINGUA OBBLIGATORIA per understood_as, not_supported, plan_name e label: {language}\n\n"
            f"RICHIESTA: {question}")
    raw, usage = call_json(_system(state, start_month, at_month, base), user, SCHEMA, "piano", model=model, max_tokens=4000)
    income_cats = [x.category for x in state.income]
    warnings: list[str] = []
    kept: list[Action] = []
    reg = assumptions_registry()
    eff_a = {k: a.value for k, a in reg.items()}
    eff_a.update(active_assumptions or {})
    ended = {i for i in raw["end_previous"] if 0 <= i < len(base)}
    quit_stops: list[Action] = []
    for i, a in enumerate(base):
        if i in ended:
            begins = a.offset + (int(eff_a[a.refs["start"].lstrip("@")]) if "start" in a.refs else a.start)
            if begins >= at_month:
                continue                                   # non ancora iniziata: semplicemente non accade
            a = a.model_copy(update={"end": at_month - a.offset, "refs": {k: v for k, v in a.refs.items() if k != "end"}})
            if a.kind == "job" and a.replaces:
                quit_stops += [Action(kind="change", target=cat, op="stop", start=at_month,
                                      label=f"{cat}: not resumed after leaving “{a.label}”") for cat in a.replaces]
        kept.append(a)
    kept += quit_stops     # lasciare un lavoro non fa tornare le entrate che aveva sostituito
    new: list[Action] = []
    for d in raw["actions"]:
        try:
            new.append(from_llm(d, income_cats, at_month))
        except Exception as e:  # noqa: BLE001
            warnings.append(f"Invalid action ignored: {str(e)[:120]}")
    # Una durata presa dal registro ("@master_duration_months") si conta da quando quella cosa e cominciata.
    # Se il piano in corso la usa gia (il master e partito prima del bivio), vale il suo punto di partenza,
    # non il mese del bivio: altrimenti "lavoro dopo il master" slitterebbe di altri due anni.
    began = {ref: b.offset for b in base for fld, ref in b.refs.items() if fld in ("start", "end")}
    new = [a.model_copy(update={"offset": min(began[r] for r in rs)}) if (rs := [r for f, r in a.refs.items() if f in ("start", "end") and r in began]) else a
           for a in new]
    new, w = validate(new, state, horizon)
    warnings += w
    # Rete di sicurezza: un nuovo lavoro stabile che sostituisce le entrate attuali prende il posto anche del lavoro
    # gia in corso nel piano. Il modello a volte dimentica di chiuderlo (end_previous) e resterebbero due stipendi.
    # Un secondo lavoro che si somma al primo ha replaces_current_income = false e non passa di qui.
    begins_of = lambda a: a.offset + (int(eff_a[a.refs["start"].lstrip("@")]) if "start" in a.refs else a.start)  # noqa: E731
    for nj in [a for a in new if a.kind == "job" and a.replaces and a.end is None and "end" not in a.refs]:
        ns = begins_of(nj)
        for i, b in enumerate(kept):
            if b.kind != "job":
                continue
            b_end = None if b.end is None and "end" not in b.refs else b.offset + (
                int(eff_a[b.refs["end"].lstrip("@")]) if "end" in b.refs else b.end)
            if begins_of(b) > ns or (b_end is not None and b_end <= ns):
                continue                                   # non ancora cominciato, oppure gia finito
            kept[i] = b.model_copy(update={"end": max(ns - b.offset, b.start), "refs": {k: v for k, v in b.refs.items() if k != "end"}})
            warnings.append(f"“{b.label}” ends when “{nj.label}” starts.")
    kept = [b for b in kept if not (b.kind == "job" and b.end is not None and "start" not in b.refs and b.end <= b.start)]
    assumptions: dict[str, float] = {}
    for a in raw["assumptions"]:
        k, v = a["key"], float(a["value"])
        if k not in reg:
            warnings.append(f"Unknown assumption ignored: {k}")
            continue
        lo, hi = reg[k].min, reg[k].max
        if lo is not None and hi is not None and not lo <= v <= hi:
            warnings.append(f"{k}: {v:g} outside [{lo:g}..{hi:g}], clamped to {min(max(v, lo), hi):g}")
            v = min(max(v, lo), hi)
        assumptions[k] = v
    # Goals are keyed by name downstream (probabilities, flags): keep each name once along the branch.
    taken = {g.name.strip().lower() for g in [*state.goals, *base_goals]}
    y0, m0 = int(start_month[:4]), int(start_month[5:7]) - 1
    goals: list[Goal] = []
    stamp = uuid.uuid4().hex[:8]         # two requests made from the same month must not share goal ids
    for g in raw.get("goals", []):
        name, low, high = g["name"].strip()[:120], min(g["low_chf"], g["high_chf"]), max(g["low_chf"], g["high_chf"])
        if not name or name.lower() in taken or not 0 < low <= high <= 1e9:
            continue
        taken.add(name.lower())
        t = m0 + min(max(int(g["month"]), at_month), horizon - 1)
        goals.append(Goal(goal_id=f"asked_{stamp}_{len(goals)}", name=name, target_chf=(low + high) / 2,
                          target_low_chf=low, target_high_chf=high, target_date=f"{y0 + t // 12}-{t % 12 + 1:02d}",
                          priority="declared", provenance="assumption"))
    base_limits = list(base_limits or [])
    new_limits = limits_ai.build(raw.get("limits", []), {c.label.strip().lower() for c in base_limits}, "asked")
    plan = Plan(id="ask", name=raw["plan_name"][:60] or "Plan", actions=kept + new, goals=base_goals + goals,
                constraints=base_limits + new_limits)
    return {"plan": plan, "city": str(raw.get("city") or "").strip()[:60], "new_goals": goals, "new_limits": new_limits, "new_actions": new, "kept_actions": kept, "ended": sorted(ended), "assumptions": assumptions,
            "understood_as": raw["understood_as"], "not_supported": raw["not_supported"], "warnings": warnings, "usage": usage}

