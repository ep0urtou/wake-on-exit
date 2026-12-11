import json
import tempfile
import unittest
from pathlib import Path

from cost_analysis import ML, analyse, overhead, price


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

    def test_ml_pattern_ignores_page_evaluate_and_matches_training_scripts(self):
        self.assertFalse(ML.search("await page.evaluate(() => 1)"))
        self.assertFalse(ML.search("cd research-eval && ls"))
        self.assertTrue(ML.search("python3 train_lora.py --epochs 3"))
        self.assertTrue(ML.search("python bench_tts.py"))

    def test_episode_grouping(self):
        def usage(total, cached):
            return {"input_tokens": total, "cached_input_tokens": cached, "output_tokens": 10}
        def request(second, calls, total):
            return [*calls, {"timestamp": f"2026-12-01T00:{second // 60:02d}:{second % 60:02d}Z", "type": "event_msg",
                    "payload": {"type": "token_count", "info": {"total_token_usage": {"total_tokens": total},
                                                               "last_token_usage": usage(1000, 900)}}}]
        launch = {"type": "response_item", "payload": {"type": "custom_tool_call", "call_id": "l", "name": "exec",
                  "input": "await tools.exec_command({cmd:'python train.py'})"}}
        launched = {"type": "response_item", "payload": {"type": "custom_tool_call_output", "call_id": "l",
                    "output": "Script running with cell ID 7"}}
        poll = lambda i: {"type": "response_item", "payload": {"type": "function_call", "call_id": f"p{i}", "name": "wait",
                          "arguments": json.dumps({"cell_id": "7"})}}
        done = {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "p3",
                "output": "{\"exit_code\":0}"}}
        records = [*request(0, [launch], 1), launched, *request(60, [poll(1)], 2), *request(180, [poll(2)], 3),
                   *request(300, [poll(3)], 4), done, *request(310, [], 5)]
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "t.jsonl").write_text("\n".join(map(json.dumps, records)) + "\n")
            episodes = analyse([Path(folder, "t.jsonl")])[0]
        self.assertEqual(len(episodes), 1)
        self.assertEqual((episodes[0]["polls"], round(episodes[0]["seconds"]), episodes[0]["ml"], episodes[0]["exited"]), (3, 300, True, True))


if __name__ == "__main__":
    unittest.main()
