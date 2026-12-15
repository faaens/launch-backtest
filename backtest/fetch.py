"""Download the first hours of minute candles for every pool in a launch universe, dead pools included.

python -m backtest.fetch <universe.db> <candles.db> [hours=6] [gap_seconds=3] [sample=2]

The universe is any sqlite file with a `pools(address, dex, created_at, liquidity0, price0)` table, such as one
recorded from GeckoTerminal's new_pools feed. Candles come from the CoinGecko onchain API (keyless).
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

API = "https://api.geckoterminal.com/api/v2/networks/solana"
SCHEMA = """
create table if not exists candles(pool text, t integer, o real, h real, l real, c real, v real, primary key(pool, t));
create table if not exists fetched(pool text primary key, dex text, created_at text, liquidity0 real, price0 real,
  n integer, fetched_at text);
"""


def get(path: str, tries: int = 5) -> dict | None:
    for attempt in range(tries):
        try:
            req = urllib.request.Request(API + path, headers={"Accept": "application/json", "User-Agent": "launch-backtest/0.1"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code == 429:
                time.sleep(20 * (attempt + 1))
                continue
            raise
        except OSError:  # URLError, timeouts, connection resets
            time.sleep(5 * (attempt + 1))
    raise RuntimeError("API kept refusing " + path)


def in_sample(address: str, n: int) -> bool:
    """Deterministic 1-in-n random sample by address hash, blind to how the pool performed."""
    return int(hashlib.sha256(address.encode()).hexdigest(), 16) % n == 0


def ts(iso: str) -> int:
    return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp())


def main() -> None:
    uni, out = sys.argv[1], sys.argv[2]
    hours = float(sys.argv[3]) if len(sys.argv) > 3 else 6
    gap = float(sys.argv[4]) if len(sys.argv) > 4 else 3
    sample = int(sys.argv[5]) if len(sys.argv) > 5 else 2
    db = sqlite3.connect(out)
    db.executescript(SCHEMA)
    src = sqlite3.connect(f"file:{uni}?mode=ro", uri=True)
    while True:
        done = {r[0] for r in db.execute("select pool from fetched")}
        cutoff = time.time() - hours * 3600
        todo = [r for r in src.execute("select address, dex, created_at, liquidity0, price0 from pools order by created_at")
                if r[0] not in done and ts(r[2]) <= cutoff and in_sample(r[0], sample)]
        if not todo:
            time.sleep(120)
            continue
        for addr, dex, created, liq0, p0 in todo:
            end = ts(created) + int(hours * 3600) + 60
            try:
                d = get(f"/pools/{addr}/ohlcv/minute?aggregate=1&limit={int(hours * 60) + 5}&before_timestamp={end}&currency=usd")
            except (RuntimeError, OSError) as e:
                print(datetime.now(timezone.utc).isoformat(timespec="seconds"), "skip for now", addr, e, flush=True)
                time.sleep(60)
                continue  # not marked fetched, so the next pass retries it
            rows = (((d or {}).get("data") or {}).get("attributes") or {}).get("ohlcv_list") or []
            db.executemany("insert or ignore into candles values(?,?,?,?,?,?,?)", [(addr, *r[:6]) for r in rows])
            db.execute("insert or replace into fetched values(?,?,?,?,?,?,?)",
                       (addr, dex, created, liq0, p0, len(rows), datetime.now(timezone.utc).isoformat(timespec="seconds")))
            db.commit()
            time.sleep(gap)
        print(datetime.now(timezone.utc).isoformat(timespec="seconds"), "fetched", len(todo), flush=True)


if __name__ == "__main__":
    main()
