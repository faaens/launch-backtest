"""Run a grid of entry rules over the fetched pools and write docs/results.json.

python -m backtest.run <universe.db> <candles.db> [out=docs/results.json]

Each rule runs twice: on every pool in the sample (the honest number) and on the pools that were still
alive 6 hours later (what you get if you backtest on today's survivors). The gap is survivorship bias.
"""
from __future__ import annotations

import itertools
import json
import sqlite3
import sys
from collections import Counter
from datetime import datetime, timezone

from .engine import Costs, Pool, Rule, simulate, summarize
from .fetch import in_sample


def ts(iso: str) -> int:
    return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp())


def load(universe: str, candles: str) -> tuple[list[Pool], dict]:
    u = sqlite3.connect(f"file:{universe}?mode=ro", uri=True)
    c = sqlite3.connect(f"file:{candles}?mode=ro", uri=True)
    horizons: dict[str, dict[int, float]] = {}
    stamped: dict[str, list[tuple[int, float]]] = {}
    trading6: set[str] = set()
    for addr, h, at, liq, tx in u.execute("select address, horizon, checked_at, liquidity, tx_m30 from checks"):
        if h == "6h" and tx:
            trading6.add(addr)
        horizons.setdefault(addr, {})[{"1h": 60, "6h": 360, "24h": 1440}[h]] = liq or 0.0
        stamped.setdefault(addr, []).append((ts(at), liq or 0.0))
    seen = {a: ts(f) for a, f in u.execute("select address, first_seen from pools") if f}
    bars: dict[str, list] = {}
    for pool, t, o, h, l, cl in c.execute("select pool, t, o, h, l, c from candles order by pool, t"):
        bars.setdefault(pool, []).append((t, o, h, l, cl))
    fetched = c.execute("select pool, dex, created_at, liquidity0 from fetched").fetchall()
    pools = []
    for addr, dex, created, liq0 in fetched:
        if addr not in horizons or 360 not in horizons[addr]:
            continue  # wait for the 6-hour check so every pool has the same information
        pools.append(Pool(addr, dex, ts(created), liq0 or 0.0, bars.get(addr, []), horizons[addr],
                          seen.get(addr), sorted(stamped[addr])))
    last = max((ts(r[2]) for r in fetched), default=0)
    in_window = sum(1 for (cr,) in u.execute("select created_at from pools") if ts(cr) <= last)
    funnel = {
        "recorded": in_window,                         # pools Launch Survival recorded up to the last one fetched
        "sampled": sum(1 for (a, cr) in u.execute("select address, created_at from pools")
                       if ts(cr) <= last and in_sample(a, 2)),
        "fetched": len(fetched),
        "with_6h_check": len(pools),
        "with_candles": sum(1 for p in pools if p.candles),
    }
    return pools, funnel, trading6


GRID = {
    "entry_minute": [1, 5, 15, 30],
    "min_liquidity": [0, 10_000],
    "take_profit": [50, 100, 300],
    "stop_loss": [30, 60],
    "hold_minutes": [60, 240],
}
MOVES = [(None, None, "any move"), (20, None, "already up 20%+"), (None, 0, "flat or down")]


def main() -> None:
    universe, candles = sys.argv[1], sys.argv[2]
    out = sys.argv[3] if len(sys.argv) > 3 else "docs/results.json"
    pools, funnel, trading6 = load(universe, candles)
    # a survivor still had trades in the half hour before it turned six hours old (liquidity alone is not enough:
    # a bonding curve keeps reporting liquidity long after everyone has stopped trading it)
    survivors = [p for p in pools if p.address in trading6]
    rows = []
    keys = list(GRID)
    for values in itertools.product(*GRID.values()):
        for lo, hi, move in MOVES:
            rule = Rule(**dict(zip(keys, values)), min_move=lo, max_move=hi)
            full = [t for p in pools if (t := simulate(p, rule))]
            surv = [t for p in survivors if (t := simulate(p, rule))]
            rows.append({**dict(zip(keys, values)), "move": move, "label": rule.label(), "all": summarize(full), "survivors": summarize(surv)})
    created = sorted(p.created for p in pools)
    data = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "pools": len(pools),
        "funnel": funnel,
        "survivors": len(survivors),
        # pools CoinGecko served no candles for (often deleted pools): no rule can enter them, so they are reported, not hidden
        "no_candles": sum(1 for p in pools if not p.candles),
        "no_candles_dead": sum(1 for p in pools if not p.candles and p.address not in trading6),
        "dex": Counter(p.dex for p in pools).most_common(),
        "window": [datetime.fromtimestamp(x, timezone.utc).isoformat(timespec="minutes") for x in (created[0], created[-1])] if created else None,
        "costs": Costs().__dict__,
        "grid": GRID,
        "moves": [m[2] for m in MOVES],
        "rules": rows,
    }
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, separators=(",", ":"))
    print(out, len(pools), "pools", len(survivors), "survivors", len(rows), "rules")


if __name__ == "__main__":
    main()
