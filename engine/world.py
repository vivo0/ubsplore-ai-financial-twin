"""Central deterministic world: explicit macro assumptions, no random personal events."""
from __future__ import annotations

import math

from contracts.models import World


def central_world(horizon: int, a: dict[str, float]) -> World:
    pi, g = a["inflation_annual"], a["wage_growth_real_macro"]
    eq = a["equity_return_annual"]
    if not all(math.isfinite(v) for v in (pi, g, eq, a["short_rate_annual"])):
        raise ValueError("Macro assumptions must be finite numbers")
    if pi <= -1.0:
        raise ValueError("inflation_annual must be > -1.0")
    if g <= -1.0:
        raise ValueError("wage_growth_real_macro must be > -1.0")
    if eq <= -1.0:
        raise ValueError("equity_return_annual must be > -1.0")
    r_m = (1.0 + eq) ** (1.0 / 12.0) - 1.0
    return World(
        id="central", label="Central world", horizon=horizon,
        price_index=[(1.0 + pi) ** (t / 12.0) for t in range(horizon)],
        wage_index=[((1.0 + pi) * (1.0 + g)) ** (t / 12.0) for t in range(horizon)],
        short_rate=[a["short_rate_annual"]] * horizon,
        equity_return=[r_m] * horizon,
        fx={
            "EUR": [a.get("fx_eur_chf", 0.93)] * horizon,
            "USD": [a.get("fx_usd_chf", 0.88)] * horizon,
            "GBP": [a.get("fx_gbp_chf", 1.12)] * horizon,
        },
    )


# Macro assumptions that describe the economy itself. In a simulated world they are not read as levels
# (each world has its own path): changing one moves every world by the same distance from its reference value.
MACRO_KEYS = ("inflation_annual", "wage_growth_real_macro", "short_rate_annual", "equity_return_annual",
              "fx_eur_chf", "fx_usd_chf", "fx_gbp_chf")


def shifted_world(world: World, a: dict[str, float], ref: dict[str, float]) -> World:
    """The same simulated world, moved by the difference between the active macro assumptions and the reference ones.

    "What if inflation were 4% instead of 1%" keeps each world's own ups and downs and adds three points a year
    to all of them, so the simulated ranges answer the same question as the central world.
    """
    changed = [k for k in MACRO_KEYS if k in a and k in ref and abs(a[k] - ref[k]) > 1e-12]
    if not changed:
        return world
    for k in ("inflation_annual", "wage_growth_real_macro", "equity_return_annual"):
        if a[k] <= -1.0:
            raise ValueError(f"{k} must be > -1.0")
    pi = (1.0 + a["inflation_annual"]) / (1.0 + ref["inflation_annual"])
    g = (1.0 + a["wage_growth_real_macro"]) / (1.0 + ref["wage_growth_real_macro"])
    eq = ((1.0 + a["equity_return_annual"]) / (1.0 + ref["equity_return_annual"])) ** (1.0 / 12.0)
    sr = a["short_rate_annual"] - ref["short_rate_annual"]
    fx = {c: a.get(f"fx_{c.lower()}_chf", 1.0) / ref.get(f"fx_{c.lower()}_chf", 1.0) if f"fx_{c.lower()}_chf" in ref else 1.0
          for c in world.fx}
    return world.model_copy(update={
        "price_index": [p * pi ** (t / 12.0) for t, p in enumerate(world.price_index)],
        "wage_index": [w * (pi * g) ** (t / 12.0) for t, w in enumerate(world.wage_index)],
        "short_rate": [r + sr for r in world.short_rate],
        "equity_return": [(1.0 + r) * eq - 1.0 for r in world.equity_return],
        "fx": {c: [v * fx[c] for v in path] for c, path in world.fx.items()},
    })
