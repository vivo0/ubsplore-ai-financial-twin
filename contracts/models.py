"""Schemi condivisi del gemello finanziario (contratto tra twin/, engine/, api/, web/).

Ogni valore porta la sua provenienza:
  observed   = letto dai dati sintetici
  calculated = ricavato dai dati con una regola dichiarata
  assumption = ipotesi nostra, modificabile
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator

Provenance = Literal["observed", "calculated", "assumption", "user_reported"]
FlowKind = Literal["fixed", "variable", "scheduled", "irregular"]


class Valued(BaseModel):
    value: float
    unit: str = "CHF"
    provenance: Provenance
    source: str
    note: str = ""


class Identity(BaseModel):
    profile_id: str
    display_name: str
    age: int = Field(description="Eta alla data as_of (calcolata)")
    age_at_data_start: int
    city: str
    canton: str
    country: str
    currency: str
    employment_status: str
    household_type: str
    synthetic: bool = True


class FlowLine(BaseModel):
    """Una voce ricorrente di entrata o di spesa. Importi sempre positivi."""
    category: str
    direction: Literal["income", "expense"]
    kind: FlowKind
    essential: Optional[bool] = None          # solo per le spese
    monthly_chf: float = Field(description="Ritmo mensile equivalente")
    monthly_sd_chf: float = 0.0               # variabilita osservata mese per mese
    schedule_months: list[int] = []           # per kind=scheduled: mesi dell'anno (1-12)
    amount_per_occurrence_chf: Optional[float] = None
    occurrences_per_year: Optional[float] = None
    window: str = ""                          # periodo usato per il calcolo
    provenance: Provenance = "calculated"
    rule: str = ""


class UnexpectedCalibration(BaseModel):
    """Spese impreviste della persona: escluse dal ritmo di base, usate per gli eventi."""
    n_events: int
    months_observed: int
    monthly_probability: float
    mean_chf: float
    min_chf: float
    max_chf: float
    amounts_chf: list[float]
    provenance: Provenance = "calculated"
    # Stima "mescolata": il dato personale pesa solo per quanto distingue davvero una persona dall'altra.
    # monthly_probability, mean_chf e amounts_chf sono i valori usati dal motore; qui sotto come ci si arriva.
    observed_probability: float = 0.0
    observed_mean_chf: float = 0.0
    population_probability: float = 0.0
    population_mean_chf: float = 0.0
    personal_weight_frequency: float = 1.0   # 0 = solo popolazione, 1 = solo storico personale
    personal_weight_size: float = 1.0
    population_profiles: int = 0


class Debt(BaseModel):
    liability_id: str
    liability_type: str
    principal_chf: float
    annual_interest_rate: Optional[float]
    monthly_payment_chf: float
    as_of: str
    provenance: Provenance
    note: str = ""


class Buckets(BaseModel):
    cash: Valued
    investments: Valued
    pension: Valued
    debts: list[Debt] = []


class Goal(BaseModel):
    goal_id: str
    name: str
    target_chf: float
    # Optional uncertainty around target_chf: the goal costs somewhere between these two amounts.
    target_low_chf: Optional[float] = None
    target_high_chf: Optional[float] = None
    target_date: str
    priority: str
    provenance: Provenance = "observed"


class SuggestedFork(BaseModel):
    """Bivio proposto nei dati (life-events.csv): mai eseguito, senza importi."""
    event_id: str
    event_type: str
    event_date: str
    linked_scenario_id: Optional[str] = None
    status: str


class MonthRow(BaseModel):
    month: str
    opening_chf: float
    income_chf: float
    expenses_chf: float
    net_chf: float
    closing_chf: float
    by_category: dict[str, float] = {}


class OpeningAdjustment(BaseModel):
    """Passo esplicito applicato all'inizio della simulazione (es. prestito che copre il rosso)."""
    type: Literal["loan_to_cover_overdraft"]
    lender: str
    principal_chf: float
    annual_rate_key: str
    provenance: Provenance = "assumption"
    note: str = ""


class Diagnostics(BaseModel):
    months_observed: int
    avg_monthly_income_chf: float
    avg_monthly_expenses_chf: float
    avg_monthly_net_chf: float
    baseline_monthly_net_chf: float
    first_negative_month: Optional[str]
    months_negative: int
    savings_rate: Optional[float]
    drift_expenses_last12_vs_first12: Optional[float]
    drift_income_last12_vs_first12: Optional[float]
    sustainable: bool
    reconciled: bool
    reconciliation_max_abs_diff_chf: float


class TwinState(BaseModel):
    schema_version: str = "0.1"
    as_of: str
    identity: Identity
    buckets: Buckets
    income: list[FlowLine]
    expenses: list[FlowLine]
    unexpected: UnexpectedCalibration
    goals: list[Goal] = []
    suggested_forks: list[SuggestedFork] = []
    opening_adjustments: list[OpeningAdjustment] = []
    history: list[MonthRow] = []
    diagnostics: Diagnostics
    notes: list[str] = []


# --------------------------------------------------------------------------- #
# Motore: ipotesi, decisioni, piani, mondi, traiettorie
# --------------------------------------------------------------------------- #
class Assumption(BaseModel):
    key: str
    value: float
    min: Optional[float] = None
    max: Optional[float] = None
    unit: str = ""
    source_type: Literal["official", "public_data", "team_assumption"] = "team_assumption"
    source: str = ""
    note: str = ""


EffectType = Literal[
    "add_job",            # nuovo lavoro (lordo annuo); puo sostituire altre entrate
    "stop_income",        # termina un'entrata esistente
    "set_expense",        # fissa il ritmo mensile di una categoria
    "scale_expense",      # moltiplica una categoria
    "add_expense",        # nuova voce mensile
    "remove_expense",     # elimina una categoria (anche quelle a date fisse)
    "schedule_expense",   # pagamento a mesi fissi dell'anno (es. tasse semestrali)
    "one_off",            # movimento una tantum (negativo = costo)
    "monthly_investment", # trasferimento mensile dalla liquidita agli investimenti
]


class Effect(BaseModel):
    type: EffectType
    start: int = 0                    # mesi dopo l'inizio della decisione
    end: Optional[int] = None         # escluso; None = fino alla fine
    label: str = ""
    category: Optional[str] = None
    amount: Optional[float] = None    # CHF (o valuta indicata) al mese / per pagamento / una tantum
    factor: Optional[float] = None
    months: list[int] = []            # mesi dell'anno per schedule_expense
    currency: str = "CHF"
    essential: Optional[bool] = None
    gross_annual: Optional[float] = None
    growth_real: float = 0.0          # crescita reale annua dello stipendio
    tax_region: str = "CH-VD"
    replaces: list[str] = []          # id delle entrate sostituite da add_job
    # i valori possono rimandare al registro delle ipotesi: {"amount": "@tuition_semester"}
    refs: dict[str, str] = {}


ActionKind = Literal[
    "flow",      # soldi che entrano o escono: una volta, ogni mese, o in mesi fissi dell'anno
    "job",       # lavoro dipendente: il motore ricava trattenute, imposte, previdenza, rischio di perderlo
    "change",    # modifica una voce che esiste gia: scala, imposta, ferma
    "transfer",  # sposta soldi dalla liquidita agli investimenti
    "loan",      # prestito con rata: capitale, tasso, durata
    "asset",     # bene posseduto: prezzo, variazione annua del valore, eventuale vendita
]


class Action(BaseModel):
    """Una frase del linguaggio del motore. Un piano e una lista di azioni; non esistono casi speciali.

    I tempi sono in mesi dall'inizio della simulazione (offset + start). I numeri possono rimandare
    al registro delle ipotesi (refs) e dichiarano da dove vengono (sources).
    """
    kind: ActionKind
    label: str = ""
    start: int = 0
    end: Optional[int] = None         # escluso; None = fino alla fine
    offset: int = 0                   # spostamento dell'intera azione (bivio a meta percorso)
    condition: Literal["always", "while_in_debt", "while_debt_free", "while_unemployed"] = "always"
    # flow / transfer / loan / asset / change(set)
    amount: Optional[float] = None
    currency: str = "CHF"
    # flow
    direction: Literal["in", "out"] = "out"
    cadence: Literal["monthly", "yearly", "once"] = "monthly"
    months: list[int] = []            # mesi dell'anno per cadence = yearly
    index: Literal["prices", "wages", "none"] = "prices"
    category: Optional[str] = None
    essential: bool = False
    # change
    target: Optional[str] = None      # categoria di spesa o di entrata, "*", "non_essential", "jobs"
    op: Optional[Literal["scale", "set", "stop"]] = None
    factor: Optional[float] = None
    # job
    gross_annual: Optional[float] = None
    share: float = 1.0                # quota di tempo pieno
    growth_real: float = 0.0
    tax_region: str = "CH-VD"
    replaces: list[str] = []          # entrate esistenti che questo lavoro sostituisce
    secured: bool = False             # lavoro gia ottenuto: comincia alla data indicata, senza mesi di ricerca
    # loan / asset
    rate: Optional[float] = None      # tasso annuo del prestito, o variazione annua del valore del bene
    term_months: Optional[int] = None
    # loan: come si rimborsa il capitale, e se il tasso e fisso o segue il tasso a breve (rate = margine sopra)
    amortization: Literal["annuity", "linear", "interest_only"] = "annuity"
    rate_basis: Literal["fixed", "short_rate_plus"] = "fixed"
    # asset: costi che il motore calcola dal prezzo e dal valore (es. una casa), come quote
    purchase_cost_rate: Optional[float] = None   # una tantum all'acquisto, quota del prezzo
    upkeep_rate: Optional[float] = None          # ogni anno, quota del valore del bene
    refs: dict[str, str] = {}         # campo -> "@chiave_del_registro"
    sources: dict[str, str] = {}      # campo -> user | registry | estimate (da dove viene il numero)


class Decision(BaseModel):
    id: str
    name: str
    description: str = ""
    catalog_ids: list[str] = []       # scenari del catalogo ufficiale coperti (S001...)
    effects: list[Effect]


class PlannedDecision(BaseModel):
    decision_id: str
    start_month: int = 0
    overrides: dict[str, float] = {}  # ipotesi cambiate solo per questa decisione


# --------------------------------------------------------------------------- #
# Constraints: limits a trajectory is checked against (user-defined or model)
# --------------------------------------------------------------------------- #
ConstraintKind = Literal[
    "min_liquidity",   # floor on liquid wealth = cash + investments - flexible credit (same as kpis.min_liquid_wealth)
    "max_dsr",         # ceiling on monthly scheduled debt-service ratio (MonthLedger.debt_service_ratio)
    "no_new_credit",   # ceiling on cumulative new borrowing (credit_draw + loan_draw); threshold None = 0
    "max_credit",      # ceiling on flexible credit needed (credit balance + unfunded shortfall)
]
ConstraintSource = Literal["user", "scenario", "default"]
_MONETARY_KINDS = ("min_liquidity", "no_new_credit", "max_credit")


class Constraint(BaseModel):
    """A limit a trajectory is checked against. Pure evaluation — never alters the simulation.

    source: user = stated by the person; scenario = imposed by the scenario/plan or an assumption override;
    default = model default from params/assumptions.csv. Monetary thresholds are nominal CHF.
    """
    id: str = Field(min_length=1, max_length=64)
    kind: ConstraintKind
    threshold: Optional[float] = None
    currency: str = "CHF"
    source: ConstraintSource = "user"
    label: str = ""

    @model_validator(mode="after")
    def _check(self) -> "Constraint":
        if self.threshold is None and self.kind != "no_new_credit":
            raise ValueError(f"constraint '{self.id}': kind '{self.kind}' needs a threshold")
        if self.kind in _MONETARY_KINDS and self.currency != "CHF":
            raise ValueError(f"constraint '{self.id}': only CHF thresholds are supported (the engine works in CHF)")
        return self


class ConstraintResult(BaseModel):
    """How one trajectory fares against one constraint, month by month (end-of-month values).

    Sign convention: margin >= 0 means met; margin < 0 means breached by |margin|.
      floors   (min_liquidity):                     margin = worst_value - threshold (worst = lowest)
      ceilings (max_dsr, max_credit, no_new_credit): margin = threshold - worst_value (worst = highest)
    worst_value / margin are None for max_dsr when some month has debt service with zero net income.
    """
    id: str
    kind: ConstraintKind
    source: ConstraintSource
    threshold: Optional[float]
    unit: str = "CHF"
    label: str = ""
    met: bool
    first_breach_month: Optional[str] = None
    months_in_breach: int = 0
    worst_value: Optional[float] = None
    margin: Optional[float] = None
    provenance: Literal["calculated"] = "calculated"


class Plan(BaseModel):
    id: str
    name: str
    decisions: list[PlannedDecision] = []
    actions: list[Action] = []        # linguaggio del motore: il piano composto direttamente
    overrides: dict[str, float] = {}  # ipotesi cambiate per tutto il piano
    goals: list[Goal] = []            # obiettivi dichiarati lungo questo ramo, oltre a quelli del profilo
    constraints: list[Constraint] = []  # limiti dichiarati dalla persona: il motore li verifica, non li impone


class World(BaseModel):
    """Il 'meteo economico' mese per mese. Il mondo centrale usa i valori piu probabili."""
    id: str = "central"
    label: str = "Mondo centrale"
    horizon: int
    price_index: list[float]          # 1.0 al mese 0
    wage_index: list[float]
    short_rate: list[float]           # annuo, es. 0.005
    equity_return: list[float]        # mensile
    fx: dict[str, list[float]] = {}   # CHF per unita di valuta estera
    unemployment: list[float] = []    # tasso di disoccupazione (per gli eventi personali)


class MonthLedger(BaseModel):
    t: int
    month: str
    age: int
    cash: float
    investments: float
    pension: float
    debt: float
    assets: float = 0.0               # beni posseduti (casa, auto), al valore corrente
    loans: float = 0.0                # prestiti con rata, quota del debito
    net_worth: float
    price_index: float = 1.0          # indice dei prezzi (1.0 al mese 0)
    net_worth_real: float = 0.0       # patrimonio netto in CHF reali (potere d'acquisto iniziale)
    income_net: float
    expenses: float
    flows: dict[str, float]           # movimenti di cassa con segno
    transfers: dict[str, float]       # spostamenti tra contenitori (non cambiano il patrimonio)
    non_cash: dict[str, float]        # rendimenti e contributi che non passano dalla cassa
    events: list[str] = []
    in_credit: bool = False
    shortfall: float = 0.0
    debt_service_ratio: Optional[float] = None
    dsr_breach: bool = False


class Trajectory(BaseModel):
    profile_id: str
    plan_id: str
    plan_name: str
    world_id: str
    start_month: str
    horizon: int
    assumptions_used: dict[str, float]
    opening: dict[str, float]
    months: list[MonthLedger]
    kpis: dict[str, Optional[float]]
    sustainable: bool
    unsustainable_from: Optional[str] = None
    goal_status: list[dict] = []
    # Per ogni acquisto finanziato con un'ipoteca: le regole con cui una banca svizzera lo valuterebbe.
    # E un'informazione: il motore simula comunque il piano.
    lending_checks: list[dict] = []
    checks: dict[str, object]
    provenance: str = "Synthetic data used for UBS challenge"
    disclaimer: str = "Exploratory conditional simulation under explicit assumptions — not a forecast or financial advice."
    limitations: list[str] = Field(default_factory=lambda: [
        "Uses synthetic data for the UBS challenge (not real client records or representative Swiss population statistics).",
        "Cantonal tax table covers CH-VD indicatively; other Swiss cantons fall back to CH-VD with a warning.",
        "Macro parameters (inflation, returns, FX) are conditional model assumptions, not guaranteed forecasts.",
    ])
