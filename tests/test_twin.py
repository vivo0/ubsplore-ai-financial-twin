import pytest

from twin.build_state import build_state
from twin.reconcile import reconcile_all, summary
from twin.sources import profiles


@pytest.fixture(scope="module")
def alexia():
    return build_state("P00001")


def test_all_profiles_reconcile_with_cash_balances():
    s = summary(reconcile_all())
    assert s["profiles"] == 1200
    assert s["failed"] == []
    assert s["profile_months_checked"] == 28800


def test_alexia_observed_facts(alexia):
    by = {x.category: x for x in alexia.expenses}
    assert by["housing_rent"].monthly_chf == 900.0
    assert by["health_insurance"].monthly_chf == 250.0
    assert alexia.buckets.cash.value == -16741.11
    assert alexia.diagnostics.first_negative_month == "2025-09"
    assert alexia.identity.city == "Lausanne" and alexia.identity.age == 22
    assert alexia.unexpected.n_events == 3


def test_alexia_overdraft_becomes_explicit_loan(alexia):
    (adj,) = alexia.opening_adjustments
    assert adj.principal_chf == 16741.11 and adj.provenance == "assumption"


def test_history_identity_holds_every_month(alexia):
    h = alexia.history
    assert len(h) == 24 and h[0].opening_chf == 8000.0
    for prev, cur in zip(h, h[1:]):
        assert abs(cur.opening_chf - prev.closing_chf) < 0.011
    for m in h:
        assert abs(m.opening_chf + m.income_chf - m.expenses_chf - m.closing_chf) < 0.011
        assert abs(sum(m.by_category.values()) - m.net_chf) < 0.011


def test_baseline_is_close_to_observed_average(alexia):
    d = alexia.diagnostics
    assert abs(d.baseline_monthly_net_chf - d.avg_monthly_net_chf) < 100


def test_every_profile_builds_and_is_consistent():
    n_unsustainable = 0
    for pid in profiles()["profile_id"]:
        s = build_state(pid, include_history=False)
        assert s.diagnostics.reconciled
        assert all(x.monthly_chf >= 0 for x in s.income + s.expenses)
        assert (s.buckets.cash.value < 0) == bool(s.opening_adjustments)
        n_unsustainable += not s.diagnostics.sustainable
    assert 0 < n_unsustainable < 1200
