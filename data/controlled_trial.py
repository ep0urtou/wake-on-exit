#!/usr/bin/env python3
"""Same wait, twice, on GPT-6.2 Sol: poll until it ends, or end the turn and be resumed.

Runs real `codex exec` sessions in a throwaway CODEX_HOME (spends real quota) and
reports the token usage Codex recorded, priced with cost_analysis.price.

Every arm starts from its own random text, so no arm can warm another one's prompt cache.
The wake arm makes one launch call and ends its turn, then is resumed with the result,
as a real wake does: three requests with a command, against many polls.
"""
import argparse
import json
import os
import random
import shutil
import string
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from cost_analysis import USD_PER_EUR, price, thread_requests

MODEL = "gpt-6.2-sol"
RESULT = "step 40/40 done, validation loss 0.213, exit code 0"


def filler(words, salt):
    """Random text standing in for the earlier conversation of a long session."""
    rng = random.Random(salt)
    vocabulary = ["".join(rng.choices(string.ascii_lowercase, k=rng.randint(3, 9))) for _ in range(3000)]
    return f"[session notes {salt}]\n" + " ".join(rng.choices(vocabulary, k=words))


def codex(home, work, arguments, prompt=None):
    subprocess.run(["codex", "exec", *arguments], cwd=work, env={**os.environ, "CODEX_HOME": str(home)}, input=prompt,
                   text=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=5400)


def trial(arm, seconds, words):
    root = Path(tempfile.mkdtemp(prefix="wake-trial-"))
    home, work = root / "home", root / "work"
    home.mkdir()
    work.mkdir()
    shutil.copy(Path.home() / ".codex/auth.json", home / "auth.json")
    salt = f"{arm}-{seconds}-{words}-{time.time_ns()}"
    notes = filler(words, salt) + "\n\n" if words else ""
    command = f"sleep {seconds}; echo '{RESULT}'"
    options = ["--skip-git-repo-check", "-m", MODEL]
    started = time.monotonic()
    try:
        if arm == "poll":
            codex(home, work, [*options, "--sandbox", "workspace-write", "-"],
                  notes + f"Run this training command and wait until it finishes, however long it takes: {command}\n"
                  "Then report the final line in one sentence.")
        else:
            codex(home, work, [*options, "--sandbox", "workspace-write", "-"],
                  notes + "Launch a training command by running exactly: echo armed\n"
                  "Its real output will arrive later: you will be resumed with it. After the launch, end your turn "
                  "with one short line and do not wait.")
            thread = next(home.rglob("rollout-*.jsonl")).stem[-36:]
            time.sleep(seconds)
            codex(home, work, ["resume", "--skip-git-repo-check", "-m", MODEL, "--sandbox", "workspace-write", thread, "-"],
                  f"[wake-on-exit] \"training\" succeeded after {seconds}s. Output: {RESULT}\n"
                  "Report the final line in one sentence.")
        requests = [r for path in home.rglob("rollout-*.jsonl") for r in thread_requests(path)]
    finally:
        (home / "auth.json").unlink(missing_ok=True)
    total = lambda field: sum(r["usage"].get(field, 0) for r in requests)
    cost = sum(price(r["usage"]) for r in requests)
    return {"arm": arm, "wait_s": seconds, "filler_words": words, "requests": len(requests),
            "input_tokens": total("input_tokens"), "cached_input_tokens": total("cached_input_tokens"),
            "cache_write_input_tokens": total("cache_write_input_tokens"), "output_tokens": total("output_tokens"),
            "first_request_input_tokens": requests[0]["usage"].get("input_tokens") if requests else None,
            "cost_usd": round(cost, 5), "cost_eur": round(cost / USD_PER_EUR, 5), "elapsed_s": round(time.monotonic() - started)}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--waits", type=int, nargs="+", default=[360, 2100])
    parser.add_argument("--words", type=int, nargs="+", default=[0, 40000], help="words of earlier conversation")
    parser.add_argument("--output", type=Path, default=Path("trial.json"))
    args = parser.parse_args()
    jobs = [(arm, seconds, words) for words in args.words for seconds in args.waits for arm in ("poll", "wake")]
    print(f"::progress 0/{len(jobs)} trials running", flush=True)
    results = []
    with ThreadPoolExecutor(len(jobs)) as pool:
        for future in [pool.submit(trial, *job) for job in jobs]:
            try:
                results.append(future.result())
            except Exception as error:  # keep the other arms if one fails
                results.append({"error": type(error).__name__})
            print(f"::progress {len(results)}/{len(jobs)} {results[-1]}", flush=True)
            args.output.write_text(json.dumps({"model": MODEL, "trials": results}, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
