#!/usr/bin/env python3
"""What would waking instead of polling have saved, priced at GPT-6.2 Sol list rates?

Reads Codex rollout files and prints aggregates only.

An *episode* is a run of consecutive pure-poll requests in one thread (see
measure_polling.py). Episodes shorter than two minutes are left alone: a wake is
not worth it there. For the others:

    net saving = cost of the polls
               - one extra request to end the turn (context read from cache)
               - cache penalty on resume: the share of the context found uncached
                 after real wakes of similar length in these same logs

Usage is priced as if every request had been billed on the API at Sol's list
price, whatever model and plan actually served it.
"""
import argparse
import collections
import json
import re
import statistics
from datetime import datetime
from pathlib import Path

from measure_polling import ANY_TOOL, CELL_ID, SHELL_TOOLS, is_poll

# USD per million tokens, https://developers.openai.com/api/docs/pricing (2026-12-11), standard tier.
PRICES = {"input": 2.0, "cached": 0.10, "write": 2.50, "output": 10.0}
LONG_CONTEXT = 272_000
LONG_FACTOR = {"input": 2, "cached": 2, "write": 2, "output": 1.5}
USD_PER_EUR = 1.0820  # ECB reference rate, 2026-12-11
MIN_EPISODE_S = 120
TURN_END_OUTPUT_TOKENS = 150
WAKE_MARKERS = ("[Réveil après commande]", "[wake-on-exit]")
# Training and benchmark runs. "eval", "evaluate" and "bench" alone also match page.evaluate, shell eval
# and folder names, so only script-like and flag-like forms count.
ML = re.compile(
    r"(?<![\w.])(train|finetune|fine[-_]tune|lora|torchrun|accelerate launch|vllm|colab)\w*"
    r"|(?<![\w.-])(train|bench|benchmark|eval|evaluate)[_-]\w*\.(py|sh)|\b(train|bench|benchmark|eval|evaluate)\w*\.py"
    r"|--epochs?\b|\bnvidia-smi\b|run_(pair|benchmark|eval)",
    re.I,
)
EXIT_CODE = re.compile(r'exit_code\\*"?\s*:\s*-?\d')
BUCKETS = ((600, "2-10 min"), (1800, "10-30 min"), (float("inf"), "30 min and more"))


def price(usage):
    total, cached = usage.get("input_tokens", 0), usage.get("cached_input_tokens", 0)
    write = usage.get("cache_write_input_tokens", 0)
    long = total > LONG_CONTEXT
    rate = {k: v * (LONG_FACTOR[k] if long else 1) for k, v in PRICES.items()}
    return (max(total - cached - write, 0) * rate["input"] + cached * rate["cached"]
            + write * rate["write"] + usage.get("output_tokens", 0) * rate["output"]) / 1e6


def bucket(seconds):
    return next(name for limit, name in BUCKETS if seconds < limit)


def seconds_between(start, end):
    parse = lambda value: datetime.fromisoformat(value.replace("Z", "+00:00"))
    return (parse(end) - parse(start)).total_seconds()


def thread_requests(path):
    """Yield one dict per model request, in order."""
    calls, previous_total, model, woke = [], None, None, False
    shell_scripts, shell_cells, outputs = set(), set(), {}
    with path.open(encoding="utf-8", errors="replace") as lines:
        for line in lines:
            if not ('"token_count"' in line or '_call' in line or '"turn_context"' in line
                    or any(marker[1:9] in line for marker in WAKE_MARKERS)):
                continue
            try:
                record = json.loads(line)
            except ValueError:
                continue
            payload = record.get("payload") or {}
            kind = payload.get("type")
            if record.get("type") == "turn_context":
                model = payload.get("model", model)
            elif kind == "message" and payload.get("role") == "user":
                text = "".join(part.get("text", "") for part in payload.get("content") or [])
                woke = woke or text.lstrip().startswith(WAKE_MARKERS)
            elif kind in ("function_call", "custom_tool_call"):
                text = payload.get("input") or payload.get("arguments") or ""
                shell = bool(SHELL_TOOLS & set(ANY_TOOL.findall(text))) or payload.get("name") in SHELL_TOOLS
                if shell:
                    shell_scripts.add(payload.get("call_id"))
                calls.append((payload.get("call_id"), is_poll(payload, shell_cells), text if shell else ""))
            elif kind in ("function_call_output", "custom_tool_call_output"):
                outputs[payload.get("call_id")] = json.dumps(payload.get("output"))[:3000]
                found = CELL_ID.search(json.dumps(payload.get("output"))[:600])
                if found and payload.get("call_id") in shell_scripts:
                    shell_cells.add(found.group(1))
            elif kind == "token_count":
                info = payload.get("info") or {}
                total, last = info.get("total_token_usage"), info.get("last_token_usage")
                if not last or total == previous_total:
                    continue
                previous_total = total
                yield {"time": record.get("timestamp", ""), "usage": last, "model": model, "woke": woke,
                       "calls": calls, "total": (total or {}).get("total_tokens"), "outputs": outputs}
                calls, woke = [], False


def analyse(files):
    seen = set()
    episodes, wakes, threads, measured = [], [], [], []
    months = collections.defaultdict(collections.Counter)
    for path in files:
        thread = {"cost": 0.0, "requests": 0, "episodes": [], "project": path.stem}
        open_polls, previous, command, armed = [], None, "", None
        for request in thread_requests(path):
            usage = request["usage"]
            ids = tuple(call_id for call_id, _, _ in request["calls"] if call_id)
            key = ids or (request["total"], usage.get("input_tokens"), usage.get("output_tokens"))
            duplicate = key in seen
            seen.add(key)
            poll = bool(request["calls"]) and all(flag for _, flag, _ in request["calls"])
            if not duplicate:
                cost = price(usage)
                thread["cost"] += cost
                thread["requests"] += 1
                month = months[request["time"][:7]]
                month["requests"] += 1
                month["sol_requests"] += request["model"] == "gpt-6.2-sol"
                month["cost"] += cost
                # A real wake: how much of the context was no longer cached when the agent came back?
                if request["woke"] and previous:
                    gap = seconds_between(previous["time"], request["time"])
                    total = usage.get("input_tokens", 0)
                    if total:
                        wakes.append((gap, 1 - usage.get("cached_input_tokens", 0) / total))
                        warm = dict(usage, cached_input_tokens=total, cache_write_input_tokens=0)
                        measured.append({"gap": gap, "context": total, "extra": price(previous["usage"]) + price(usage) - price(warm)})
            if poll and not duplicate and previous:
                if not open_polls:
                    open_polls = [{"start": previous["time"], "command": command}]
                open_polls.append(request)
            elif not poll and open_polls:
                head, polls = open_polls[0], open_polls[1:]
                episode = {
                    "seconds": seconds_between(head["start"], polls[-1]["time"]),
                    "polls": len(polls), "cost": sum(price(p["usage"]) for p in polls),
                    "context": polls[-1]["usage"].get("input_tokens", 0),
                    "ml": bool(ML.search(head["command"])), "thread": len(threads), "command": head["command"][:300],
                    "exited": any(EXIT_CODE.search(polls[-1]["outputs"].get(call_id, "")) for call_id, _, _ in polls[-1]["calls"]),
                    "month": head["start"][:7],
                }
                episodes.append(episode)
                thread["episodes"].append(episode)
                open_polls = []
            for _, _, text in request["calls"]:
                if "exec_command" in text or '"cmd"' in text:
                    command = text[:4000]
            previous = request
        threads.append(thread)
    return episodes, wakes, threads, months, measured


def cache_miss_by_bucket(wakes):
    """Median uncached share of the context on the first request after a real wake."""
    shares = collections.defaultdict(list)
    for gap, share in wakes:
        if gap >= MIN_EPISODE_S:
            shares[bucket(gap)].append(share)
    return {name: {"wakes": len(values), "median_uncached_share": round(statistics.median(values), 4),
                   "mean_uncached_share": round(statistics.fmean(values), 4)}
            for name, values in shares.items()}


def overhead(episode, misses):
    # Mean, not median: a wake that finds a cold cache is rare and expensive, and must be paid for.
    name = bucket(episode["seconds"])
    share = misses[name]["mean_uncached_share"] if name in misses else 1.0
    long = episode["context"] > LONG_CONTEXT
    rate = {k: v * (LONG_FACTOR[k] if long else 1) for k, v in PRICES.items()}
    turn_end = episode["context"] * rate["cached"] + TURN_END_OUTPUT_TOKENS * rate["output"]
    resume_penalty = share * episode["context"] * (rate["write"] - rate["cached"])
    return (turn_end + resume_penalty) / 1e6


def summary(episodes, misses):
    paid = sum(e["cost"] for e in episodes)
    extra = sum(overhead(e, misses) for e in episodes)
    return {
        "episodes": len(episodes), "polls": sum(e["polls"] for e in episodes),
        "hours_waiting": round(sum(e["seconds"] for e in episodes) / 3600, 1),
        "median_context_tokens": int(statistics.median(e["context"] for e in episodes)) if episodes else 0,
        "polling_cost_usd": round(paid, 2), "wake_overhead_usd": round(extra, 2),
        "net_saving_usd": round(paid - extra, 2), "net_saving_eur": round((paid - extra) / USD_PER_EUR, 2),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", nargs="?", type=Path, default=Path.home() / ".codex/sessions")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    episodes, wakes, threads, months, measured = analyse(sorted(args.folder.rglob("*.jsonl")))
    misses = cache_miss_by_bucket(wakes)
    total = sum(t["cost"] for t in threads)
    # Only waits that ended with the command exiting can be replaced by a wake on exit.
    long_episodes = [e for e in episodes if e["seconds"] >= MIN_EPISODE_S and e["exited"]]
    never_exited = [e for e in episodes if e["seconds"] >= MIN_EPISODE_S and not e["exited"]]
    ml = [e for e in long_episodes if e["ml"]]
    ml_all = ml
    ml_threads = {e["thread"] for e in ml}
    ml_cost = sum(threads[i]["cost"] for i in ml_threads)

    def group(selected):
        result = summary(selected, misses)
        result["share_of_all_spend_percent"] = round(100 * result["net_saving_usd"] / total, 2) if total else 0
        return result

    ml_group = group(ml)
    ml_group["sessions"] = len(ml_threads)
    ml_group["sessions_total_cost_usd"] = round(ml_cost, 2)
    ml_group["share_of_these_sessions_percent"] = round(100 * ml_group["net_saving_usd"] / ml_cost, 2) if ml_cost else 0
    top = sorted(ml_threads, key=lambda i: -sum(e["seconds"] for e in threads[i]["episodes"] if e["ml"]))[:5]
    report = {
        "prices_usd_per_million": PRICES, "usd_per_eur": USD_PER_EUR,
        "total_cost_at_sol_list_price_usd": round(total, 2),
        "total_cost_eur": round(total / USD_PER_EUR, 2),
        "requests_on_sol_percent": {m: round(100 * c["sol_requests"] / c["requests"], 1) for m, c in sorted(months.items())},
        "ml_pattern_matches": dict(collections.Counter(m.group(0).lower() for e in ml_all for m in [ML.search(e["command"])] if m).most_common(12)),
        "real_wakes_cache": misses,
        "all_polling_share_percent": round(100 * sum(e["cost"] for e in episodes) / total, 2),
        "under_2_min": {"episodes": len(episodes) - len(long_episodes),
                        "polling_cost_usd": round(sum(e["cost"] for e in episodes if e["seconds"] < MIN_EPISODE_S), 2)},
        "2_min_and_more_not_ending_in_an_exit": {"episodes": len(never_exited),
                                                   "polling_cost_usd": round(sum(e["cost"] for e in never_exited), 2)},
        "2_min_and_more": group(long_episodes),
        "december_only": {**summary([e for e in long_episodes if e["month"] == "2026-12"], misses),
                          "month_cost_usd": round(months["2026-12"]["cost"], 2),
                          "share_of_month_percent": round(100 * (summary([e for e in long_episodes if e["month"] == "2026-12"], misses)["net_saving_usd"]) / months["2026-12"]["cost"], 2)},
        "real_wakes_overhead_usd": {
            "count": len(measured), "measured": round(sum(m["extra"] for m in measured), 2),
            "modelled_for_the_same_wakes": round(sum(overhead({"seconds": m["gap"], "context": m["context"]}, misses) for m in measured), 2)},
        "by_duration": {name: group([e for e in long_episodes if bucket(e["seconds"]) == name]) for _, name in BUCKETS},
        "ml_runs": ml_group,
        "longest_ml_sessions": [
            {"cost_usd": round(threads[i]["cost"], 2), "requests": threads[i]["requests"],
             **{k: v for k, v in summary([e for e in threads[i]["episodes"] if e["ml"] and e["seconds"] >= MIN_EPISODE_S], misses).items()}}
            for i in top
        ],
    }
    text = json.dumps(report, indent=2)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
