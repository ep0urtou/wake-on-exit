import unittest

from cost_analysis import overhead, price


class CostTest(unittest.TestCase):
    def test_price_splits_cached_written_and_fresh_input(self):
        usage = {"input_tokens": 100_000, "cached_input_tokens": 80_000, "cache_write_input_tokens": 10_000, "output_tokens": 1_000}
        self.assertAlmostEqual(price(usage), (10_000 * 2 + 80_000 * 0.10 + 10_000 * 2.5 + 1_000 * 10) / 1e6)

    def test_long_context_rates_apply_above_272k(self):
        self.assertAlmostEqual(price({"input_tokens": 300_000, "output_tokens": 1_000}), (300_000 * 4 + 1_000 * 15) / 1e6)

    def test_a_cold_resume_costs_more_than_a_warm_one(self):
        episode = {"seconds": 3000, "context": 100_000}
        warm = overhead(episode, {"30 min and more": {"mean_uncached_share": 0.0}})
        cold = overhead(episode, {})
        self.assertAlmostEqual(cold - warm, 100_000 * (2.5 - 0.10) / 1e6)


if __name__ == "__main__":
    unittest.main()
