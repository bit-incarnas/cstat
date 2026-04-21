# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

`cstat` is a Claude Code plugin (`plugins/cstat/.claude-plugin/plugin.json`) that renders a multi-line status line showing live usage metrics for Claude Max/Pro subscriptions. It is distributed as a single Python script with zero external dependencies (stdlib only) plus a JSON config and three slash commands.

## Repo layout

This repo is itself a single-plugin marketplace. The top-level `.claude-plugin/marketplace.json` registers one plugin, `cstat`, whose files all live under `plugins/cstat/` (`.claude-plugin/plugin.json`, `scripts/statusline.py`, `config/defaults.json`, `commands/*.md`). Claude Code's marketplace schema requires plugins to live in a subdirectory of the marketplace root, not at the root itself.

## Running / testing the status line

No build, no test suite, no lint config. The script is invoked by Claude Code's `statusLine` setting, which pipes session JSON on stdin and expects ANSI output on stdout. To exercise it manually:

```bash
echo '{"cwd":"'"$PWD"'","version":"2.1.87","context_window":{"context_window_size":1000000,"current_usage":{"input_tokens":50000,"output_tokens":1000,"cache_read_input_tokens":120000,"cache_creation_input_tokens":5000}}}' | python3 plugins/cstat/scripts/statusline.py
```

Cache lives at `/tmp/cstat_cache/`. Delete it to force a cold render: `rm -rf /tmp/cstat_cache`.

## Architecture

Data flow on every status-line refresh (Claude Code invokes the script per tick):

1. **stdin JSON** — current session state from Claude Code (`cwd`, `version`, `context_window`, `transcript_path`, `gitBranch`, `output_style`, `vim`, `agent`, `worktree`).
2. **`~/.claude/` reads** — `stats-cache.json` (historical daily averages), `settings.json` (hook count), `.mcp.json` (server count), `commands/*.md` (skill count), `sessions/*.json` + `projects/<encoded-cwd>/<session>/subagents/*.jsonl` (active subagent count), and `projects/*/*.jsonl` (live message counts over 5h / today / week windows).
3. **Project-local reads** — `<cwd>/.claude/settings.json` and `<cwd>/.mcp.json` merge into the counts above.
4. **Config** — `plugins/cstat/config/defaults.json` controls which of the four sections render and which plan's rate limits apply.
5. **Render** — four section builders (`build_env_section`, `build_context_section`, `build_usage_section`, `build_pwd_section`) each produce one line, gated by `config["display"]` toggles. `build_status_line` concatenates.

Key cross-cutting concerns:

- **File-based cache with per-key TTLs** (`CACHE_TTLS` dict, `cache_get` / `cache_set`). Expensive reads — transcript scans, `git status`, `git log`, subagent detection, hook/skill/MCP counts — are all cached. TTLs are tuned so "is a subagent running right now?" stays responsive (5s) while counting ~/.claude/commands/ rarely re-runs (300s).
- **Usage metrics come from Claude Code's stdin `rate_limits` object**, which carries the same server-side percentages and reset timestamps that `/usage` and the claude.ai graphs show (`five_hour.used_percentage`, `five_hour.resets_at`, `seven_day.used_percentage`, `seven_day.resets_at`). Requires Claude Code ≥ 2.1.80; when absent, the USE line renders zeros and em-dash countdowns. The "Today / avg" counters are always pulled from `stats-cache.json`'s `dailyActivity`.
- **Model name leads the ENV line.** `build_env_section` reads `stdin_data["model"]["display_name"]` (a Claude Code–friendly string like "Opus 4.7") and renders it bold as the first element. Falls through silently when absent.
- **Effort level on the CONTEXT line.** `get_effort_level` reads `~/.claude/settings.json`'s `effortLevel` key (set by the `/effort` slash command). Values rendered with intensity glyphs: `low` ○ dim, `medium` ◐ cyan, `high` ● green, `xhigh` ● yellow, `max` ⬤ red. Cached 10s since it only changes when the user runs `/effort`.
- **Non-breaking spaces everywhere.** `main()` replaces every regular space with `\u00a0` before printing so Claude Code's status-line renderer doesn't collapse runs of whitespace. When editing separators / labels inside section builders, use `NBSP` explicitly — don't rely on the blanket replace for things that need to stay as single spaces.
- **Subagent project-path encoding.** `count_active_subagents` encodes a cwd to the on-disk project dir name by stripping leading `/` and replacing `/` and `_` with `-`. If you change this, cross-check against what Claude Code actually writes to `~/.claude/projects/`.
- **Permission-mode badge is read by tailing the transcript.** Claude Code does not pipe the current mode on statusline stdin — confirmed against the documented schema and changelog. Instead, every `user` message and every `permission-mode` toggle record in the session's JSONL transcript carries a top-level `permissionMode` field. `_tail_permission_mode` reads the last ~64KB of `stdin_data["transcript_path"]` and returns the most recent value (cached 5s via `CACHE_TTLS["permission_mode"]`). `_get_permission_badge` still probes `stdin_data["permissionMode"]` / `permission_mode` first in case Claude Code ever adds it to stdin. Chips: `plan`, `acceptEdits`, `auto`, `bypassPermissions` — default mode shows no chip. Vim mode is deliberately not rendered: Claude Code shows its own `-- INSERT --` indicator in the input box.

## Slash commands

Three commands in `plugins/cstat/commands/` (setup, stats, configure). They're prompts, not code — they instruct Claude how to mutate `~/.claude/settings.json` or `plugins/cstat/config/defaults.json` on the user's behalf. When the plugin is installed via `/plugin install cstat@status-bar`, the commands are auto-registered as `/cstat:setup`, `/cstat:stats`, `/cstat:configure` and `${CLAUDE_PLUGIN_ROOT}` resolves to the plugin root at runtime.

## Conventions

- Stdlib only. Do not add dependencies — the script must run under whatever `python3` the user has.
- Silent failure on I/O. Every filesystem / subprocess call is wrapped so a missing file or broken JSON degrades one section rather than crashing the whole status line.
- New sections follow the pattern: add a `showX` key in `plugins/cstat/config/defaults.json`, write a `build_x_section(stdin_data, config)` that early-returns `""` when disabled, append to `build_status_line`.
