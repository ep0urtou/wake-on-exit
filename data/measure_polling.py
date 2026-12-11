#!/usr/bin/env python3
"""How many model requests did an agent spend only checking on a running command?

Reads Codex CLI rollout files (~/.codex/sessions) line by line and prints
aggregates only: no command, path or message ever leaves this script.

A request is a "pure poll" when every tool call it made was a check on a running
shell command: `write_stdin` with nothing to write, or `wait` on an exec cell
that ran `exec_command` or `write_stdin`. Waits on cells that ran anything else
(sub-agents, web, other tools) or that cannot be traced are not counted.
"""
import argparse
import collections
import json
import re
from pathlib import Path

STDIN_CALL = re.compile(r"tools\.write_stdin\(\s*\{(.*?)\}\s*\)", re.S)
ANY_TOOL = re.compile(r"tools\.(\w+)")
SHELL_TOOLS = {"exec_command", "write_stdin"}
CELL_ID = re.compile(r"Script running with cell ID ([\w:.-]+)")
TYPED = re.compile(r"""\bchars\s*:\s*(?!(?:""|''|``))""")


def is_poll(payload, shell_cells):
    """`shell_cells` holds the ids of exec cells known to be running a shell command."""
    name = payload.get("name")
    if payload.get("type") == "function_call":
        if name not in ("wait", "write_stdin"):
            return False
        try:
            arguments = json.loads(payload.get("arguments") or "{}")
        except ValueError:
            return False
        if name == "wait":
            return str(arguments.get("cell_id")) in shell_cells
        return not arguments.get("chars")
    if name != "exec":
        return False
    script = payload.get("input") or ""
    tools = ANY_TOOL.findall(script)
    if not tools or set(tools) != {"write_stdin"}:
        return False
    return not any(TYPED.search(body) for body in STDIN_CALL.findall(script))


def requests(path):
    """Yield (month, timestamp, usage, poll flags of the calls made by this request)."""
    calls, previous_total = [], None
    shell_scripts, shell_cells = set(), set()
    with path.open(encoding="utf-8", errors="replace") as lines:
        for line in lines:
            if '"token_count"' not in line and '_call' not in line:
                continue
            try:
                record = json.loads(line)
            except ValueError:
                continue
            payload = record.get("payload") or {}
            if payload.get("type") in ("function_call", "custom_tool_call"):
                if SHELL_TOOLS & set(ANY_TOOL.findall(payload.get("input") or "")):
                    shell_scripts.add(payload.get("call_id"))
                calls.append((payload.get("call_id"), is_poll(payload, shell_cells)))
            elif payload.get("type") in ("function_call_output", "custom_tool_call_output"):
                found = CELL_ID.search(json.dumps(payload.get("output"))[:600])
                if found and payload.get("call_id") in shell_scripts:
                    shell_cells.add(found.group(1))
            elif payload.get("type") == "token_count":
                info = payload.get("info") or {}
                total, last = info.get("total_token_usage"), info.get("last_token_usage")
                if not last or total == previous_total:
                    continue
                previous_total = total
                stamp = record.get("timestamp", "")
                yield stamp[:7], stamp, last, calls
                calls = []


def measure(files):
    seen_calls, seen_requests = set(), set()
    months = collections.defaultdict(collections.Counter)
    for path in files:
        for month, stamp, usage, calls in requests(path):
            # Forked threads copy their parent's history: count each request once.
            ids = [call_id for call_id, _ in calls if call_id]
            key = tuple(ids) or (stamp, usage.get("total_tokens"))
            if key in seen_requests or any(call_id in seen_calls for call_id in ids):
                continue
            seen_requests.add(key)
            seen_calls.update(ids)
            poll = bool(calls) and all(flag for _, flag in calls)
            for prefix in ("all", "poll") if poll else ("all",):
                bucket = months[month]
                bucket[f"{prefix}_requests"] += 1
                bucket[f"{prefix}_input_tokens"] += usage.get("input_tokens", 0)
                bucket[f"{prefix}_cached_input_tokens"] += usage.get("cached_input_tokens", 0)
                bucket[f"{prefix}_output_tokens"] += usage.get("output_tokens", 0)
    return months


def share(counts, field):
    total = counts[f"all_{field}"]
    return round(100 * counts[f"poll_{field}"] / total, 2) if total else 0.0


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folders", nargs="*", type=Path, default=[Path.home() / ".codex/sessions"])
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    files = sorted(f for folder in args.folders for f in folder.rglob("*.jsonl"))
    months = measure(files)
    total = sum(months.values(), collections.Counter())
    report = {
        "session_files": len(files),
        "months": {month: dict(sorted(counts.items())) for month, counts in sorted(months.items())},
        "total": dict(sorted(total.items())),
        "poll_share_percent": {f: share(total, f) for f in ("requests", "input_tokens", "output_tokens")},
    }
    text = json.dumps(report, indent=2)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
