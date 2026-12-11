# wake-on-exit

Your coding agent does not need to watch a build. It arms a wake, ends its turn, and the
same conversation is resumed when the command ends, whether it succeeded or failed.

A small [Agent Skill](https://agentskills.io) with one standard-library Python script, for
**Claude Code** and **Codex CLI** (see the sandbox note below).

## Codex users: read this first

The Codex sandbox kills detached processes and blocks the network, so a wake armed inside it
would never arrive. The script detects this and answers `Not armed`. It works only when the
arm command is allowed to run outside the sandbox. Claude Code has been tested end to end
(the agent arms the wake itself); on Codex, only the resume from outside the sandbox has.

## Install

```bash
git clone https://github.com/ep0urtou/wake-on-exit
mkdir -p ~/.claude/skills ~/.codex/skills
cp -r wake-on-exit/skills/wake-on-exit ~/.claude/skills/    # Claude Code
cp -r wake-on-exit/skills/wake-on-exit ~/.codex/skills/     # Codex CLI
```

Needs Python 3.10+, `bash`, Linux or macOS, and the agent's CLI on `PATH`.

## Use without the skill

```bash
python3 skills/wake-on-exit/scripts/wake_on_exit.py \
    --agent claude --session <session-id> --label "build" -- 'make && make test'
python3 skills/wake-on-exit/scripts/wake_on_exit.py list
```

Logs and replies are kept in `~/.local/state/wake-on-exit/` (`WAKE_ON_EXIT_DIR` to change it).

## What it is, and what it is not

- Interactive Claude Code already resumes the agent after a `run_in_background` command.
  This script is for Codex CLI, and for headless runs that end before their command does.
- The resume is headless. A terminal UI left open on the same conversation does not show it:
  read the `.reply` file, or reopen the session.
- Do not type in the same conversation while its command is still running.
- Other sandboxes that block detached processes or network access will stop it from working too.
- This is new code: it has passed its tests and a few trial runs, not weeks of real work.
- The tail of the command output is sent to the model. Do not use it on commands that
  print secrets.

## How much does polling cost?

`data/measure_polling.py` reads your own Codex session files and prints how many model
requests did nothing but check on a running command. It outputs counts only.

```bash
python3 data/measure_polling.py
python3 data/cost_analysis.py --output data/cost.json   # priced and detailed, kept out of Git
```

One developer's Codex CLI sessions, July to December 11, 2026 (`data/polling.json`):

| | All requests | Only checking on a shell command | Share |
| --- | ---: | ---: | ---: |
| Model requests | 528,707 | 44,118 | 8.3 % |
| Input tokens | 83.5 billion | 7.0 billion | 8.4 % |
| Input tokens not served from cache | 1.66 billion | 65 million | 3.9 % |
| Output tokens | 300 million | 6 million | 2.1 % |

Read it with care: the monthly share of requests ranges from 3 % to 18 %, 99 % of the input
spent polling was cached (and so billed far below full price), and some waits are too short to
be worth a wake. This is how often polling happened, not a measured saving, and nothing here
shows that a wake tool reduced it.

## What would waking have saved?

`data/cost_analysis.py` prices the same Codex sessions at GPT-6.2 Sol's
[list rates](https://developers.openai.com/api/docs/pricing) (USD 2 input, 0.10 cached, 2.50 cache write,
10 output per million tokens; doubled input and x1.5 output above 272K tokens), as if every request had
been billed on the API. It keeps only waits of two minutes or more **that ended with the command exiting**
(a wake on exit cannot replace the others), and subtracts what a wake costs: one more request to end the
turn, plus the share of the context found uncached after real wakes of similar length in the same logs.
EUR at the ECB rate of 2026-12-11 (1 EUR = 1.0820 USD).

| Waits of 2 min or more | Episodes | Hours waiting | Polling | Wake overhead | Saved | Share of spend |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Ending in an exit | 348 | 39 | USD 66 | USD 13 | **EUR 49** | **0.3 %** |
| of which ML runs (21 sessions) | 83 | 9 | USD 19 | USD 4 | **EUR 14** | **0.44 % of those sessions' cost** |
| Not ending in an exit | 677 | n/a | USD 123 | n/a | not replaceable | |

The first version of this table said EUR 144 and 0.9 %: it counted every wait as if a command had exited.
Most waits are short: 324 of the 348 last under ten minutes. Waits under two minutes (25,660 episodes,
USD 869) are not worth a wake and are left alone.

Why the money is small although 8 % of requests were polls: a poll re-reads a context that is already
cached, at USD 0.10 per million tokens. The saving is real but modest; what polling mostly costs is requests.

ML runs are the waits whose launching command mentions training, fine-tuning, benchmark scripts, vLLM, Colab,
`nvidia-smi` or `--epochs`: an approximation. December alone, the only month that ran almost entirely on Sol,
has too few such waits (2) to give a figure.

Check of the overhead model: for the 149 real wakes in the logs, the measured extra cost is USD 8.96 and the
model gives USD 11.66 for the same wakes, so the model is somewhat pessimistic for the wake.

Limits: only November and December requests ran on Sol (37 % and 99.6 %), earlier months are priced as if they
had. The logs show a subscription rate limit, so this is list-price equivalent, not money paid. No wake was
compared with polling on the same task: this is modelled, not measured.

A controlled run on `gpt-6.2-sol` (`data/controlled_trial.py`: same wait polled or woken, with a large
earlier conversation, six and thirty-five minutes) is being re-run after the first one proved unfair to the
wake arm. Its numbers will be added here.

## Related work

[agent-resume](https://github.com/megamen32/agent-resume) is an MCP and CLI helper that also
resumes a local coding agent after background work, with more triggers than this script.
wake-on-exit is deliberately small: one skill, one file, no server.

## Tests

```bash
python3 -m unittest tests/test_wake_on_exit.py
cd data && python3 -m unittest test_measure_polling test_cost_analysis
```

MIT licence.
