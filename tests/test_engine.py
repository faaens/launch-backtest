import unittest

from backtest.engine import Costs, Pool, Rule, impact, liquidity_at, simulate, summarize

T0 = 1_800_000_000


def pool(prices, liq0=20_000, liq=None, start=0):
    """One candle a minute from `start`: (o, h, l, c) given as close prices with flat candles unless a tuple."""
    candles = []
    for i, p in enumerate(prices):
        o, h, l, c = p if isinstance(p, tuple) else (p, p, p, p)
        candles.append((T0 + (start + i) * 60, o, h, l, c))
    return Pool("P", "pump-fun", T0, liq0, candles, liq or {60: liq0, 360: liq0})


class Engine(unittest.TestCase):
    def test_flat_price_loses_only_costs(self):
        t = simulate(pool([1.0] * 200), Rule(entry_minute=5, hold_minutes=60))
        cost = 1 - (0.99 * (1 - impact(100, 20_000))) ** 2
        self.assertAlmostEqual(t.ret, -cost, places=3)
        self.assertEqual(t.exit_reason, "time")

    def test_take_profit(self):
        prices = [1.0] * 10 + [(1.0, 3.0, 1.0, 2.5)] + [2.5] * 100
        t = simulate(pool(prices), Rule(entry_minute=5, take_profit=100, stop_loss=50))
        self.assertEqual(t.exit_reason, "target")
        self.assertGreater(t.ret, 0.9)

    def test_rug_fills_at_the_low_and_dead_pool_takes_the_rest(self):
        prices = [1.0] * 10 + [(1.0, 1.0, 0.001, 0.001)]
        t = simulate(pool(prices, liq={60: 10, 360: 0}), Rule(entry_minute=5, stop_loss=30))
        self.assertLess(t.ret, -0.99)

    def test_dead_pool_at_exit(self):
        t = simulate(pool([1.0] * 30, liq={60: 0, 360: 0}), Rule(entry_minute=5, hold_minutes=120))
        self.assertEqual(t.exit_reason, "dead pool")
        self.assertLess(t.ret, -0.99)

    def test_filters(self):
        p = pool([1.0, 1.0, 1.0, 1.0, 1.0, 2.0] + [2.0] * 50)
        self.assertIsNone(simulate(p, Rule(entry_minute=5, min_move=150)))
        self.assertIsNotNone(simulate(p, Rule(entry_minute=5, min_move=50)))
        self.assertIsNone(simulate(p, Rule(entry_minute=5, max_move=10)))
        self.assertIsNone(simulate(p, Rule(min_liquidity=50_000)))
        self.assertIsNone(simulate(p, Rule(dex="pumpswap")))

    def test_no_trade_before_entry_means_no_entry(self):
        self.assertIsNone(simulate(pool([1.0] * 5, start=30), Rule(entry_minute=5)))

    def test_impact_and_liquidity(self):
        self.assertAlmostEqual(impact(100, 200), 0.5)
        self.assertEqual(impact(100, 0), 1.0)
        p = pool([1.0], liq0=1000, liq={60: 0})
        self.assertAlmostEqual(liquidity_at(p, 30), 500)
        self.assertEqual(liquidity_at(p, 500), 0)

    def test_summary(self):
        s = summarize([simulate(pool([1.0] * 200), Rule())] * 3)
        self.assertEqual(s["n"], 3)
        self.assertEqual(s["win_rate"], 0)
        self.assertEqual(s["exits"]["time"], 3)


if __name__ == "__main__":
    unittest.main()
