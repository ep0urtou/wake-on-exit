# wake-on-exit

Your coding agent does not need to watch a build. It arms a wake, ends its turn, and the
same conversation is resumed when the command ends, whether it succeeded or failed.

A small [Agent Skill](https://agentskills.io) with one standard-library Python script, for
**Codex CLI** and **Claude Code**.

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
- A sandbox that blocks detached processes or network access will stop it from working.
- The tail of the command output is sent to the model. Do not use it on commands that
  print secrets.

## How much does polling cost?

`data/measure_polling.py` reads your own Codex session files and prints how many model
requests did nothing but check on a running command. It outputs counts only.

```bash
python3 data/measure_polling.py
```

One developer's Codex CLI sessions, July to December 11, 2026 (`data/polling.json`):

| | All requests | Only checking on a command | Share |
| --- | ---: | ---: | ---: |
| Model requests | 528,706 | 48,612 | 9.2 % |
| Input tokens | 83.5 billion | 7.8 billion | 9.4 % |
| Input tokens not served from cache | 1.66 billion | 70 million | 4.3 % |
| Output tokens | 300 million | 7 million | 2.4 % |

Read it with care: the monthly share of requests ranges from 3 % to 20 %, 99 % of the input
spent polling was cached (and so billed far below full price), and some waits are too short to
be worth a wake. This is how often polling happened, not a measured saving.

## Tests

```bash
python3 -m unittest tests/test_wake_on_exit.py
cd data && python3 -m unittest test_measure_polling
```

MIT licence.
