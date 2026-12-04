"""User-declared starting figures. These profiles travel with the simulation request."""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from contracts.models import (
    Buckets, Debt, Diagnostics, FlowLine, Goal, Identity, OpeningAdjustment, TwinState, UnexpectedCalibration, Valued,
)

PERSONAL_ID = "personal"
# Same opening date as the challenge's ten-year scenarios and economic paths.
AS_OF = "2026-12-31"
ShortText = Annotated[str, Field(min_length=1, max_length=120)]
Amount = Annotated[float, Field(ge=-1e12, le=1e12, allow_inf_nan=False)]
Kind = Literal["cash", "investments", "pension", "debt", "net_worth", "income", "rent", "expense", "total_expenses"]


class ProfileError(ValueError):
    """The declared figures contradict each other. `code` lets the interface say so in its own language."""
    MESSAGES = {
        "net_worth_mismatch": {
            "it": "Il patrimonio netto e i saldi indicati non coincidono. Precisa liquidità, investimenti e debiti.",
            "en": "The net worth and the balances you gave do not add up. Please specify cash, investments and debts.",
            "de": "Das Nettovermögen und die angegebenen Saldi stimmen nicht überein. Bitte Liquidität, Anlagen und Schulden angeben.",
            "fr": "La fortune nette et les soldes indiqués ne concordent pas. Précise liquidités, placements et dettes.",
        },
        "expenses_below_items": {
            "it": "Le spese totali sono inferiori alle singole voci. Controlla gli importi e la frequenza.",
            "en": "Total expenses are lower than the individual items. Please check the amounts and how often they occur.",
            "de": "Die Gesamtausgaben sind tiefer als die einzelnen Posten. Bitte Beträge und Häufigkeit prüfen.",
            "fr": "Les dépenses totales sont inférieures aux postes individuels. Vérifie les montants et la fréquence.",
        },
    }

    def __init__(self, code: str):
        super().__init__(self.MESSAGES[code]["it"])
        self.code = code

    def message(self, lang: str) -> str:
        return self.MESSAGES[self.code].get(lang, self.MESSAGES[self.code]["en"])


class ProfileIdentity(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: ShortText
    age: int = Field(ge=1, le=120, strict=True)
    residence: ShortText


class SetupInput(ProfileIdentity):
    details: str = Field(default="", max_length=4000)
    goals: str = Field(default="", max_length=2000)
    lang: str = Field(default="it", pattern="^(en|it|de|fr)$")   # language of questions back to the person


class FinancialItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Kind
    amount: Amount
    period: Literal["balance", "monthly", "annual"]

    @model_validator(mode="after")
    def consistent_units(self):
        stock = self.kind in {"cash", "investments", "pension", "debt", "net_worth"}
        if stock != (self.period == "balance"):
            raise ValueError("Invalid period for this figure")
        if self.amount < 0 and self.kind not in {"cash", "net_worth"}:
            raise ValueError("This amount must be non-negative")
        return self


class FinancialDetails(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[FinancialItem] = Field(max_length=60)
    employment: Literal["employed", "part_time", "student", "unemployed", "retired", "self_employed", "unspecified"]


class PersonalGoal(BaseModel):
    """A goal in the person's own words. The amount and date are our translation, never shown to the user."""
    model_config = ConfigDict(extra="forbid")
    name: ShortText
    target_low_chf: float = Field(gt=0, le=1e9, allow_inf_nan=False)
    target_high_chf: float = Field(gt=0, le=1e9, allow_inf_nan=False)
    target_date: str = Field(pattern=r"^20\d\d-(0[1-9]|1[0-2])$")

    @model_validator(mode="after")
    def ordered(self):
        if self.target_low_chf > self.target_high_chf:
            raise ValueError("Goal range is inverted")
        return self

    def goal(self, goal_id: str) -> Goal:
        return Goal(goal_id=goal_id, name=self.name, target_chf=(self.target_low_chf + self.target_high_chf) / 2,
                    target_low_chf=self.target_low_chf, target_high_chf=self.target_high_chf,
                    target_date=self.target_date, priority="declared", provenance="assumption")


class PersonalProfile(ProfileIdentity):
    finances: FinancialDetails
    goals: list[PersonalGoal] = Field(default_factory=list, max_length=8)

    def twin(self) -> TwinState:
        amounts: dict[str, float] = {}
        for item in self.finances.items:
            value = item.amount / 12 if item.period == "annual" else item.amount
            amounts[item.kind] = amounts.get(item.kind, 0) + value
        investment = amounts.get("investments", 0)
        pension = amounts.get("pension", 0)
        debt = amounts.get("debt", 0)
        cash = amounts.get("cash", 0)
        notes = ["Unspecified amounts start at zero. All figures are in CHF."]
        if "net_worth" in amounts:
            residual = amounts["net_worth"] + debt - investment - pension
            if "cash" in amounts and abs(cash - residual) > 0.01:
                raise ProfileError("net_worth_mismatch")
            cash = residual
            if "cash" not in amounts:
                notes.append("Unallocated net worth is included in the opening cash balance.")

        rent = amounts.get("rent", 0)
        other = amounts.get("expense", 0)
        if "total_expenses" in amounts:
            if amounts["total_expenses"] + 0.01 < rent + other:
                raise ProfileError("expenses_below_items")
            other = max(0, amounts["total_expenses"] - rent)
        income = amounts.get("income", 0)
        balance = income - rent - other

        def valued(value: float, supplied: bool) -> Valued:
            return Valued(value=round(value, 2), provenance="user_reported" if supplied else "assumption",
                          source="Profile setup" if supplied else "Unspecified; starts at zero")

        return TwinState(
            as_of=AS_OF, identity=Identity(profile_id=PERSONAL_ID, display_name=self.name, age=self.age,
                age_at_data_start=self.age, city=self.residence, canton="", country="", currency="CHF",
                employment_status=self.finances.employment, household_type="unspecified", synthetic=False),
            buckets=Buckets(cash=valued(cash, "cash" in amounts or "net_worth" in amounts),
                investments=valued(investment, "investments" in amounts), pension=valued(pension, "pension" in amounts),
                debts=[Debt(liability_id="opening_debt", liability_type="declared_debt", principal_chf=debt,
                    annual_interest_rate=None, monthly_payment_chf=0, as_of=AS_OF, provenance="user_reported")] if debt else []),
            income=[FlowLine(category="salary_or_support", direction="income", kind="fixed", monthly_chf=income,
                             provenance="user_reported")] if income else [],
            expenses=[FlowLine(category=key, direction="expense", kind=kind, monthly_chf=value,
                               essential=essential, provenance="user_reported")
                      for key, kind, value, essential in (("housing_rent", "fixed", rent, True),
                                                           ("other_expenses", "variable", other, None)) if value],
            opening_adjustments=[OpeningAdjustment(type="loan_to_cover_overdraft", lender="Opening overdraft",
                principal_chf=-cash, annual_rate_key="loan_spread_annual", note="Declared negative cash balance.")] if cash < 0 else [],
            unexpected=UnexpectedCalibration(n_events=0, months_observed=0, monthly_probability=0, mean_chf=0,
                min_chf=0, max_chf=0, amounts_chf=[], provenance="assumption"),
            diagnostics=Diagnostics(months_observed=0, avg_monthly_income_chf=income, avg_monthly_expenses_chf=rent+other,
                avg_monthly_net_chf=balance, baseline_monthly_net_chf=balance, first_negative_month=None,
                months_negative=0, savings_rate=None, drift_expenses_last12_vs_first12=None,
                drift_income_last12_vs_first12=None, sustainable=balance >= 0, reconciled=False, reconciliation_max_abs_diff_chf=0),
            goals=[g.goal(f"personal_{i}") for i, g in enumerate(self.goals)],
            notes=notes,
        )
