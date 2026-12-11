import json
import tempfile
import unittest
from pathlib import Path

from measure_polling import is_poll, measure


def call(call_id, name="wait", **extra):
    payload = {"type": "function_call", "call_id": call_id, "name": name, "arguments": json.dumps({"cell_id": "1"}), **extra}
    return {"type": "response_item", "payload": payload}


def usage(total, stamp="2026-12-01T00:00:00Z"):
    info = {"total_token_usage": {"total_tokens": total}, "last_token_usage": {"input_tokens": 100, "output_tokens": 5, "total_tokens": 105}}
    return {"timestamp": stamp, "type": "event_msg", "payload": {"type": "token_count", "info": info}}


class PollingTest(unittest.TestCase):
    def test_what_counts_as_a_poll(self):
        script = lambda text: {"type": "custom_tool_call", "name": "exec", "input": text}
        self.assertTrue(is_poll(script('await tools.write_stdin({session_id:1,chars:""})')))
        self.assertTrue(is_poll(script("await tools.write_stdin({session_id:1})")))
        self.assertFalse(is_poll(script('await tools.write_stdin({session_id:1,chars:"y\\n"})')))
        self.assertFalse(is_poll(script('await tools.exec_command({cmd:"ls"}); await tools.write_stdin({session_id:1})')))
        self.assertFalse(is_poll({"type": "function_call", "name": "wait_agent", "arguments": "{}"}))

    def test_forked_history_is_counted_once(self):
        with tempfile.TemporaryDirectory() as folder:
            records = [call("a"), usage(105), call("b", name="exec_command"), usage(210)]
            for name in ("parent.jsonl", "fork.jsonl"):
                Path(folder, name).write_text("\n".join(map(json.dumps, records)) + "\n")
            total = measure(sorted(Path(folder).glob("*.jsonl")))["2026-12"]
            self.assertEqual((total["all_requests"], total["poll_requests"]), (2, 1))


if __name__ == "__main__":
    unittest.main()
