import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "skills/wake-on-exit/scripts/wake_on_exit.py"


class WakeTest(unittest.TestCase):
    def run_cycle(self, agent, command):
        """Launch with a fake agent CLI and return the job record and what the CLI received."""
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            fake = root / agent
            fake.write_text(f"#!{sys.executable}\nimport json,sys\njson.dump(sys.argv[1:], sys.stdout)\n")
            fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
            env = {**os.environ, "PATH": f"{root}{os.pathsep}{os.environ['PATH']}", "WAKE_ON_EXIT_DIR": str(root / "state")}
            subprocess.run(
                [sys.executable, str(SCRIPT), "--agent", agent, "--session", "abc", "--", command],
                env=env, check=True, capture_output=True,
            )
            for _ in range(100):
                records = list((root / "state").glob("*.json"))
                if records:
                    try:
                        job = json.loads(records[0].read_text())
                    except ValueError:
                        job = {}
                    if job.get("status") in ("done", "resume failed"):
                        return job, json.loads(Path(job["reply"]).read_text())
                time.sleep(0.1)
            self.fail("the command never woke the agent")

    def test_failure_wakes_claude_with_code_and_output(self):
        job, received = self.run_cycle("claude", "echo boom; false; echo unreachable")
        self.assertEqual((job["status"], job["exit_code"]), ("done", 1))
        self.assertEqual(received[:3], ["-p", "--resume", "abc"])
        self.assertIn("failed with exit code 1", received[-1])
        self.assertIn("<<<output\nboom\noutput>>>", received[-1])

    def test_codex_sandbox_is_refused_instead_of_losing_the_wake(self):
        with tempfile.TemporaryDirectory() as root:
            env = {**os.environ, "CODEX_SANDBOX_NETWORK_DISABLED": "1", "WAKE_ON_EXIT_DIR": root}
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "--agent", "codex", "--session", "abc", "--", "true"],
                env=env, capture_output=True, text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Not armed", result.stderr)
            self.assertEqual(list(Path(root).iterdir()), [])

    def test_success_wakes_codex(self):
        job, received = self.run_cycle("codex", "echo ready")
        self.assertEqual(received[:2], ["exec", "resume"])
        self.assertEqual(received[-2], "abc")
        self.assertIn("succeeded", received[-1])


if __name__ == "__main__":
    unittest.main()
