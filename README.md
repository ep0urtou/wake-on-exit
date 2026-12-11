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

## Related work

[agent-resume](https://github.com/megamen32/agent-resume) is an MCP and CLI helper that also
resumes a local coding agent after background work, with more triggers than this script.
wake-on-exit is deliberately small: one skill, one file, no server.

## Tests

```bash
python3 -m unittest tests/test_wake_on_exit.py
cd data && python3 -m unittest test_measure_polling
```

MIT licence.
