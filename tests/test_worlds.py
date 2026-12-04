import pytest

from engine.__main__ import default_plans
from engine.worlds import FILE, load_world, run_many
from twin.build_state import build_state

pytestmark = pytest.mark.skipif(not FILE.exists(), reason="mondi non esportati")


def test_world_starts_at_one_and_is_complete():
    w = load_world(0)
    assert w.price_index[0] == 1.0 and w.wage_index[0] == 1.0
    assert all(len(x) == 120 for x in (w.price_index, w.wage_index, w.short_rate, w.equity_return, w.fx["EUR"]))


def test_plans_share_worlds_and_checks_pass():
    r = run_many(build_state("P00001"), default_plans(), n=30)
    assert r["checks_failed"] == 0
    assert abs(sum(r["prob_best"].values()) - 1) < 1e-9
    assert r["plans"]["work_now"]["final_p5"] <= r["plans"]["work_now"]["final_p95"]
