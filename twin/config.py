from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "Data"
CACHE = ROOT / "data_cache"

# Classificazione dichiarata delle 15 categorie presenti nei dati.
INCOME_RECURRING = ["salary_or_support"]
INCOME_SCHEDULED = ["annual_bonus"]
EXPENSE_FIXED = ["housing_rent", "health_insurance", "utilities", "transport", "telecom"]
EXPENSE_VARIABLE_ESSENTIAL = ["groceries", "pharmacy"]
EXPENSE_VARIABLE_DISCRETIONARY = ["restaurants", "retail", "leisure"]
EXPENSE_SCHEDULED = ["education"]            # pagamenti a date fisse (es. semestre)
EXPENSE_IRREGULAR = ["travel"]               # poche volte l'anno, non essenziale
EXPENSE_UNEXPECTED = ["unexpected_expense"]  # fuori dal ritmo di base

ESSENTIAL = set(EXPENSE_FIXED + EXPENSE_VARIABLE_ESSENTIAL + EXPENSE_SCHEDULED)
KNOWN = set(
    INCOME_RECURRING + INCOME_SCHEDULED + EXPENSE_FIXED + EXPENSE_VARIABLE_ESSENTIAL
    + EXPENSE_VARIABLE_DISCRETIONARY + EXPENSE_SCHEDULED + EXPENSE_IRREGULAR + EXPENSE_UNEXPECTED
)
BASELINE_MONTHS = 12   # il ritmo di base usa gli ultimi 12 mesi osservati
TOL = 0.011            # tolleranza di riconciliazione in CHF (arrotondamento al centesimo)
