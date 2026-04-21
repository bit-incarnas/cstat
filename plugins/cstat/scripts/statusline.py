#!/usr/bin/env python3
"""cstat - Claude Code status line renderer.

Reads session JSON from stdin (provided by Claude Code's statusLine feature)
and ~/.claude/stats-cache.json for aggregate metrics. Outputs a multi-line
formatted display with ANSI colors for the status bar.

Sections: ENV | CONTEXT | USE | PWD

Zero external dependencies - stdlib only.
"""

import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# ── ANSI color codes ──────────────────────────────────────────────────────────

RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
RED = "\033[31m"
CYAN = "\033[36m"
MAGENTA = "\033[35m"
WHITE = "\033[37m"
BRIGHT_GREEN = "\033[92m"
BRIGHT_YELLOW = "\033[93m"
BRIGHT_RED = "\033[91m"
BRIGHT_CYAN = "\033[96m"
BRIGHT_MAGENTA = "\033[95m"
BRIGHT_WHITE = "\033[97m"

NBSP = "\u00a0"

# ── Paths ─────────────────────────────────────────────────────────────────────

CLAUDE_DIR = Path.home() / ".claude"
PLUGIN_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = PLUGIN_DIR / "config" / "defaults.json"
CACHE_DIR = Path("/tmp/cstat_cache")

# ── Cache TTLs (seconds) ─────────────────────────────────────────────────────

CACHE_TTLS = {
    "skills_count": 300,
    "hooks_count": 300,
    "mcp_count": 300,
    "git_status": 30,
    "git_last_commit": 60,
    "subagents": 5,
    "permission_mode": 5,
    "effort_level": 10,
}


# ── Utilities ─────────────────────────────────────────────────────────────────


def load_json(path):
    """Load a JSON file, returning None on any error."""
    try:
        with open(path, "r") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError, TypeError):
        return None


def load_config():
    """Load display configuration with defaults."""
    defaults = {
        "layout": "default",
        "display": {
            "showEnv": True,
            "showContext": True,
            "showUsage": True,
            "showPwd": True,
        },
        "plan": "Max",
        "limits": {"5h_messages": 250, "weekly_messages": 4500},
    }
    config = load_json(CONFIG_PATH)
    if config:
        if "display" in config:
            defaults["display"].update(config["display"])
        if "layout" in config:
            defaults["layout"] = config["layout"]
        if "plan" in config:
            defaults["plan"] = config["plan"]
        if "limits" in config:
            defaults["limits"].update(config["limits"])
    return defaults


def format_tokens(count):
    """Format token count in human-readable form."""
    if count >= 1_000_000:
        return f"{count / 1_000_000:.1f}M"
    if count >= 1_000:
        return f"{count / 1_000:.1f}k"
    return str(count)


def format_number(count):
    """Format a number with commas."""
    return f"{count:,}"


# ── Cache layer ───────────────────────────────────────────────────────────────


def cache_get(key, ttl_seconds):
    """Read a cached value if not expired. Returns None on miss."""
    cache_file = CACHE_DIR / f"{key}.json"
    try:
        stat = cache_file.stat()
        if time.time() - stat.st_mtime < ttl_seconds:
            with open(cache_file) as f:
                return json.load(f).get("value")
    except (OSError, json.JSONDecodeError):
        pass
    return None


def cache_set(key, value):
    """Write a value to cache. Silently fails."""
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        with open(CACHE_DIR / f"{key}.json", "w") as f:
            json.dump({"value": value}, f)
    except OSError:
        pass


# ── Data helpers ──────────────────────────────────────────────────────────────


def get_context_usage(stdin_data):
    """Calculate context window usage percentage and token counts."""
    ctx = stdin_data.get("context_window", {})
    window_size = ctx.get("context_window_size", 0)
    usage = ctx.get("current_usage", {})

    input_tokens = usage.get("input_tokens", 0)
    output_tokens = usage.get("output_tokens", 0)
    cache_read = usage.get("cache_read_input_tokens", 0)
    cache_create = usage.get("cache_creation_input_tokens", 0)

    total_tokens = input_tokens + output_tokens + cache_read + cache_create

    if window_size > 0:
        pct = (total_tokens / window_size) * 100
    else:
        pct = 0

    return {
        "percentage": min(pct, 100),
        "total_tokens": total_tokens,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cache_read": cache_read,
        "cache_create": cache_create,
        "window_size": window_size,
    }


def get_session_duration(stdin_data):
    """Calculate session duration from transcript path creation time."""
    transcript = stdin_data.get("transcript_path", "")
    if not transcript:
        return None
    try:
        stat = os.stat(transcript)
        created = getattr(stat, "st_birthtime", stat.st_ctime)
        start = datetime.fromtimestamp(created, tz=timezone.utc)
        now = datetime.now(tz=timezone.utc)
        delta = now - start
        total_seconds = int(delta.total_seconds())
        if total_seconds < 0:
            return None
        hours = total_seconds // 3600
        minutes = (total_seconds % 3600) // 60
        if hours > 0:
            return f"{hours}h{NBSP}{minutes:02d}m"
        return f"{minutes}m"
    except (OSError, ValueError):
        return None


def count_skills():
    """Count .md files in ~/.claude/commands/ (user slash commands)."""
    cached = cache_get("skills_count", CACHE_TTLS["skills_count"])
    if cached is not None:
        return cached
    count = 0
    commands_dir = CLAUDE_DIR / "commands"
    try:
        count = sum(1 for f in commands_dir.iterdir() if f.suffix == ".md")
    except OSError:
        pass
    cache_set("skills_count", count)
    return count


def get_effort_level():
    """Current reasoning effort from ~/.claude/settings.json `effortLevel` key.

    Set by the `/effort` slash command. Values: low / medium / high / xhigh / max.
    Returns empty string if unset so the caller can skip rendering.
    """
    cached = cache_get("effort_level", CACHE_TTLS["effort_level"])
    if cached is not None:
        return cached or ""
    settings = load_json(CLAUDE_DIR / "settings.json") or {}
    level = settings.get("effortLevel", "") or ""
    cache_set("effort_level", level)
    return level


def _count_hooks_in_settings(settings):
    """Count hook entries in a parsed settings dict."""
    count = 0
    if settings and "hooks" in settings:
        for _event, matchers in settings["hooks"].items():
            if isinstance(matchers, list):
                for group in matchers:
                    hooks_list = group.get("hooks", [])
                    if isinstance(hooks_list, list):
                        count += len(hooks_list)
    return count


def count_hooks(cwd=""):
    """Count hook entries in global and project settings.json."""
    cache_key = f"hooks_count_{_cwd_hash(cwd)}" if cwd else "hooks_count"
    cached = cache_get(cache_key, CACHE_TTLS["hooks_count"])
    if cached is not None:
        return cached
    count = _count_hooks_in_settings(load_json(CLAUDE_DIR / "settings.json"))
    if cwd:
        project_settings = Path(cwd) / ".claude" / "settings.json"
        count += _count_hooks_in_settings(load_json(project_settings))
    cache_set(cache_key, count)
    return count


def count_mcp_servers(cwd=""):
    """Count MCP servers from global and project .mcp.json files."""
    cache_key = f"mcp_count_{_cwd_hash(cwd)}" if cwd else "mcp_count"
    cached = cache_get(cache_key, CACHE_TTLS["mcp_count"])
    if cached is not None:
        return cached
    count = 0
    # Global MCP servers
    global_mcp = load_json(CLAUDE_DIR / ".mcp.json")
    if global_mcp and "mcpServers" in global_mcp:
        count += len(global_mcp["mcpServers"])
    # Project-level MCP servers
    if cwd:
        project_mcp = load_json(Path(cwd) / ".mcp.json")
        if project_mcp and "mcpServers" in project_mcp:
            count += len(project_mcp["mcpServers"])
    cache_set(cache_key, count)
    return count


def count_active_subagents():
    """Count currently active subagents across all active sessions.

    Checks all sessions listed in ~/.claude/sessions/ and counts
    subagent JSONL files modified within the last 30 seconds.
    """
    cached = cache_get("subagents_all", CACHE_TTLS["subagents"])
    if cached is not None:
        return cached
    count = 0
    now = time.time()
    sessions_dir = CLAUDE_DIR / "sessions"
    try:
        for session_file in sessions_dir.iterdir():
            if session_file.suffix != ".json":
                continue
            session_meta = load_json(session_file)
            if not session_meta:
                continue
            session_id = session_meta.get("sessionId", "")
            cwd = session_meta.get("cwd", "")
            if not session_id or not cwd:
                continue
            # Encode project path (leading / stripped, / and _ become -)
            if cwd.startswith("/"):
                encoded = "-" + cwd[1:].replace("/", "-").replace("_", "-")
            else:
                encoded = cwd.replace("/", "-").replace("_", "-")
            subagents_dir = CLAUDE_DIR / "projects" / encoded / session_id / "subagents"
            try:
                for f in subagents_dir.iterdir():
                    if f.suffix == ".jsonl":
                        try:
                            if now - f.stat().st_mtime < 30:
                                count += 1
                        except OSError:
                            pass
            except OSError:
                continue
    except OSError:
        pass
    cache_set("subagents_all", count)
    return count


def _cwd_hash(cwd):
    """Stable hash for cache keys (Python's hash() is seeded per-process)."""
    return hashlib.sha1(cwd.encode()).hexdigest()[:12]


def get_git_dirty(cwd):
    """Get count of modified and untracked files via git status."""
    if not cwd:
        return None
    cache_key = f"git_status_{_cwd_hash(cwd)}"
    cached = cache_get(cache_key, CACHE_TTLS["git_status"])
    if cached is not None:
        return cached or None  # False sentinel → no-repo
    try:
        result = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=cwd, capture_output=True, text=True, timeout=5,
        )
        if result.returncode != 0:
            cache_set(cache_key, False)
            return None
        lines = [l for l in result.stdout.strip().splitlines() if l]
        modified = sum(1 for l in lines if not l.startswith("??"))
        untracked = sum(1 for l in lines if l.startswith("??"))
        data = {"modified": modified, "untracked": untracked}
        cache_set(cache_key, data)
        return data
    except (OSError, subprocess.TimeoutExpired):
        cache_set(cache_key, False)
        return None


def get_last_commit_age(cwd):
    """Get time since last commit as a human-readable string."""
    if not cwd:
        return None
    cache_key = f"git_last_commit_{_cwd_hash(cwd)}"
    cached = cache_get(cache_key, CACHE_TTLS["git_last_commit"])
    if cached is not None:
        return cached or None
    try:
        result = subprocess.run(
            ["git", "log", "-1", "--format=%ct"],
            cwd=cwd, capture_output=True, text=True, timeout=5,
        )
        if result.returncode != 0 or not result.stdout.strip():
            cache_set(cache_key, False)
            return None
        ts = int(result.stdout.strip())
        delta = int(time.time()) - ts
        if delta < 60:
            age = f"{delta}s{NBSP}ago"
        elif delta < 3600:
            age = f"{delta // 60}m{NBSP}ago"
        elif delta < 86400:
            h = delta // 3600
            m = (delta % 3600) // 60
            age = f"{h}h{NBSP}{m:02d}m{NBSP}ago"
        else:
            d = delta // 86400
            age = f"{d}d{NBSP}ago"
        cache_set(cache_key, age)
        return age
    except (OSError, subprocess.TimeoutExpired, ValueError):
        cache_set(cache_key, False)
        return None


def _today_and_avg_from_cache(stats_cache):
    """Pull today's message count and daily average from stats-cache.json."""
    if not stats_cache:
        return 0, 0
    daily = stats_cache.get("dailyActivity", [])
    today_str = datetime.now().strftime("%Y-%m-%d")
    today_msgs = next(
        (e.get("messageCount", 0) for e in daily if e.get("date") == today_str),
        0,
    )
    avg = (
        round(sum(e.get("messageCount", 0) for e in daily) / len(daily))
        if daily else 0
    )
    return today_msgs, avg


def get_usage_estimates(stdin_data, stats_cache, config):
    """Read authoritative usage from Claude Code's stdin rate_limits object.

    Requires Claude Code >= 2.1.80 (when the rate_limits field was added to
    statusline stdin). When absent, sections render with "—" countdowns and 0%.
    """
    rate_limits = stdin_data.get("rate_limits") or {}
    now = time.time()
    five_h = rate_limits.get("five_hour") or {}
    seven_d = rate_limits.get("seven_day") or {}

    five_hour_pct = five_h.get("used_percentage", 0) or 0
    five_h_resets = five_h.get("resets_at", 0) or 0
    if five_h_resets > 0:
        remaining = max(0, five_h_resets - now)
        h = int(remaining) // 3600
        m = (int(remaining) % 3600) // 60
        countdown_5h = f"{h}:{m:02d}"
    else:
        countdown_5h = "—"

    seven_day_pct = seven_d.get("used_percentage", 0) or 0
    seven_d_resets = seven_d.get("resets_at", 0) or 0
    if seven_d_resets > 0:
        countdown_7d = datetime.fromtimestamp(seven_d_resets).strftime("%a %H:%M")
    else:
        countdown_7d = "—"

    today_msgs, avg_daily = _today_and_avg_from_cache(stats_cache)

    return {
        "five_hour_pct": five_hour_pct,
        "five_hour_countdown": countdown_5h,
        "weekly_pct": seven_day_pct,
        "weekly_countdown": countdown_7d,
        "today_msgs": today_msgs,
        "avg_daily_msgs": avg_daily,
    }


# ── Section builders ──────────────────────────────────────────────────────────


def build_env_section(stdin_data, config):
    """ENV: Opus 4.7 | CC: 2.1.87 | SK: 3 | HK: 5 | Py: 3.12"""
    if not config["display"].get("showEnv", True):
        return ""

    cwd = stdin_data.get("cwd", "")
    cc_version = stdin_data.get("version", "?")
    model = stdin_data.get("model") or {}
    model_name = model.get("display_name", "") if isinstance(model, dict) else ""
    skills = count_skills()
    hooks = count_hooks(cwd)
    mcp = count_mcp_servers(cwd)
    agents = count_active_subagents()
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}"

    # Color agent count: yellow when active, dim when idle
    if agents > 0:
        ag_str = f"{BRIGHT_YELLOW}AG:{NBSP}{agents}{RESET}"
    else:
        ag_str = f"AG:{NBSP}0"

    parts = []
    if model_name:
        parts.append(f"{BOLD}{model_name}{RESET}{BRIGHT_CYAN}")
    parts.extend([
        f"CC:{NBSP}{cc_version}",
        f"SK:{NBSP}{skills}",
        f"HK:{NBSP}{hooks}",
        f"MCP:{NBSP}{mcp}",
        ag_str,
        f"Py:{NBSP}{py_ver}",
    ])
    sep = f"{NBSP}{DIM}|{RESET}{NBSP}{BRIGHT_CYAN}"
    label = f"{BOLD}{BRIGHT_CYAN}\u25b8 ENV:{RESET}{NBSP}{BRIGHT_CYAN}"
    return label + sep.join(parts) + RESET


EFFORT_GLYPHS = {
    # (symbol, color) keyed to intensity
    "low":    ("\u25cb", DIM),            # hollow circle
    "medium": ("\u25d0", BRIGHT_CYAN),    # half-filled
    "high":   ("\u25cf", BRIGHT_GREEN),   # filled
    "xhigh":  ("\u25cf", BRIGHT_YELLOW),  # filled, warmer
    "max":    ("\u2b24", BRIGHT_RED),     # large filled
}


def build_context_section(stdin_data, config):
    """CONTEXT: [wide bar] 18% | 180k/1.0M | EFFORT: ● high"""
    if not config["display"].get("showContext", True):
        return ""

    ctx = get_context_usage(stdin_data)
    if ctx["window_size"] == 0:
        return ""

    pct = ctx["percentage"]
    bar_width = 30
    filled = round(min(pct, 100) / 100 * bar_width)
    empty = bar_width - filled

    if pct < 50:
        color = BRIGHT_GREEN
    elif pct < 75:
        color = BRIGHT_YELLOW
    else:
        color = BRIGHT_RED

    bar = color + "\u2593" * filled + DIM + "\u2591" * empty + RESET
    pct_str = f"{color}{pct:.0f}%{RESET}"
    token_info = f"{DIM}{format_tokens(ctx['total_tokens'])}/{format_tokens(ctx['window_size'])}{RESET}"

    label = f"{BOLD}\u25cf CONTEXT:{RESET}{NBSP}"
    line = f"{label}{bar}{NBSP}{pct_str}{NBSP}{DIM}|{RESET}{NBSP}{token_info}"

    effort = get_effort_level()
    if effort:
        glyph, ecolor = EFFORT_GLYPHS.get(effort, ("\u25cb", DIM))
        line += f"{NBSP}{DIM}|{RESET}{NBSP}EFFORT:{NBSP}{ecolor}{glyph}{NBSP}{effort}{RESET}"

    return line


def build_usage_section(stdin_data, stats_cache, config):
    """USE: 5H: 17% ↓4:59 | WK: 34% ↓Mon 00:00 | T: 45/avg:312"""
    if not config["display"].get("showUsage", True):
        return ""

    est = get_usage_estimates(stdin_data, stats_cache, config)

    def pct_color(p):
        if p < 50:
            return BRIGHT_GREEN
        if p < 80:
            return BRIGHT_YELLOW
        return BRIGHT_RED

    c5 = pct_color(est["five_hour_pct"])
    cw = pct_color(est["weekly_pct"])

    parts = [
        f"5H:{NBSP}{c5}{est['five_hour_pct']:.0f}%{RESET}{NBSP}\u2193{est['five_hour_countdown']}",
        f"7D:{NBSP}{cw}{est['weekly_pct']:.0f}%{RESET}{NBSP}\u2193{est['weekly_countdown']}",
        f"T:{NBSP}{format_number(est['today_msgs'])}/avg:{format_number(est['avg_daily_msgs'])}",
    ]

    sep = f"{NBSP}{DIM}|{RESET}{NBSP}"
    label = f"{BOLD}{BRIGHT_MAGENTA}\u25ac USE:{RESET}{NBSP}"
    return label + sep.join(parts) + RESET


PERMISSION_MODE_BADGES = {
    # Background-filled badges so the current mode is impossible to miss.
    # Format: bold + fg + bg. Padded with NBSPs for a chip-style look.
    "plan":              f"\033[1;97;45m{NBSP}PLAN{NBSP}\033[0m",                 # white on magenta
    "acceptEdits":       f"\033[1;30;102m{NBSP}ACCEPT{NBSP}EDITS{NBSP}\033[0m",   # black on bright green
    "auto":              f"\033[1;30;106m{NBSP}AUTO{NBSP}\033[0m",                # black on bright cyan
    "bypassPermissions": f"\033[1;97;41m{NBSP}\u26a0{NBSP}BYPASS{NBSP}\033[0m",   # white on red
}


def get_mode_tags(stdin_data):
    """Collect trailing mode indicators (output style, agent, worktree).

    Permission mode is rendered separately as a leading badge — see
    `_get_permission_badge`. Vim mode is intentionally omitted; Claude
    Code already renders its own vim indicator in the input box.
    """
    tags = []

    # Output style (e.g. "fast")
    style = stdin_data.get("output_style", {})
    style_name = style.get("name", "") if isinstance(style, dict) else ""
    if style_name and style_name.lower() != "normal":
        tags.append(f"{BRIGHT_YELLOW}\u26a1{style_name.upper()}{RESET}")

    # Agent name
    agent = stdin_data.get("agent", {})
    agent_name = agent.get("name", "") if isinstance(agent, dict) else ""
    if agent_name:
        tags.append(f"{BRIGHT_CYAN}AGENT:{agent_name}{RESET}")

    # Worktree
    wt = stdin_data.get("worktree", {})
    wt_name = wt.get("name", "") if isinstance(wt, dict) else ""
    if wt_name:
        tags.append(f"{MAGENTA}WT:{wt_name}{RESET}")

    return tags


def _tail_permission_mode(transcript_path):
    """Read the last user-message `permissionMode` from the transcript JSONL.

    Claude Code doesn't pipe permission mode on statusline stdin, but every
    user-message record in the transcript has `permissionMode` as a top-level
    key. Read the final ~64KB and scan bottom-up for the latest value.

    Returns the mode string ("default"/"plan"/"acceptEdits"/"bypassPermissions")
    or None. Caveat: the transcript only updates when a message is sent, so
    Shift+Tab toggles don't reflect until the next prompt.
    """
    if not transcript_path:
        return None
    cached = cache_get("permission_mode", CACHE_TTLS["permission_mode"])
    if cached is not None:
        return cached or None
    try:
        with open(transcript_path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            read_bytes = min(size, 65536)
            f.seek(size - read_bytes)
            chunk = f.read().decode("utf-8", errors="ignore")
    except OSError:
        return None
    lines = chunk.splitlines()
    # Drop first line if we started mid-record
    if read_bytes < size and lines:
        lines = lines[1:]
    for line in reversed(lines):
        line = line.strip()
        if not line or '"permissionMode"' not in line:
            continue
        try:
            entry = json.loads(line)
        except (json.JSONDecodeError, ValueError):
            continue
        mode = entry.get("permissionMode")
        if isinstance(mode, str) and mode:
            cache_set("permission_mode", mode)
            return mode
    return None


def _get_permission_badge(stdin_data):
    """Return a high-contrast badge for plan/acceptEdits/bypass, or ''."""
    pmode = (
        stdin_data.get("permissionMode")
        or stdin_data.get("permission_mode")
        or _tail_permission_mode(stdin_data.get("transcript_path", ""))
        or ""
    )
    return PERMISSION_MODE_BADGES.get(pmode, "")


def build_pwd_section(stdin_data, config):
    """PWD: [PLAN badge] project_name | Branch: main | Age: 2h 15m | [mode tags]"""
    if not config["display"].get("showPwd", True):
        return ""

    parts = []

    # Working directory (shortened)
    cwd = stdin_data.get("cwd", "")
    if cwd:
        home = str(Path.home())
        if cwd == home:
            display_cwd = "~"
        elif cwd.startswith(home + "/"):
            rel = cwd[len(home) + 1:]
            display_cwd = rel if len(rel) <= 30 else Path(cwd).name
        else:
            display_cwd = Path(cwd).name
        parts.append(display_cwd)

    # Git branch
    branch = stdin_data.get("gitBranch", "")
    if branch:
        parts.append(f"Branch:{NBSP}{branch}")

    # Git dirty status
    dirty = get_git_dirty(cwd)
    if dirty and (dirty["modified"] or dirty["untracked"]):
        dirty_parts = []
        if dirty["modified"]:
            dirty_parts.append(f"{BRIGHT_YELLOW}{dirty['modified']}M{RESET}")
        if dirty["untracked"]:
            dirty_parts.append(f"{DIM}{dirty['untracked']}U{RESET}")
        parts.append(f"{BRIGHT_WHITE}{''.join(dirty_parts)}")

    # Last commit age
    commit_age = get_last_commit_age(cwd)
    if commit_age:
        parts.append(f"Commit:{NBSP}{commit_age}")

    # Session age
    duration = get_session_duration(stdin_data)
    if duration:
        parts.append(f"Age:{NBSP}{duration}")

    # Trailing mode tags (output style, agent, worktree)
    mode_tags = get_mode_tags(stdin_data)
    if mode_tags:
        parts.append(f"{NBSP}".join(mode_tags))

    if not parts:
        return ""

    sep = f"{NBSP}{DIM}|{RESET}{NBSP}{BRIGHT_WHITE}"
    label = f"{BOLD}{BRIGHT_WHITE}\u25c6 PWD:{RESET}{NBSP}"
    # Permission-mode badge leads the line so it's impossible to miss
    badge = _get_permission_badge(stdin_data)
    prefix = f"{badge}{NBSP}{BRIGHT_WHITE}" if badge else BRIGHT_WHITE
    return label + prefix + sep.join(parts) + RESET


# ── Assembler ─────────────────────────────────────────────────────────────────


def build_status_line(stdin_data, config):
    """Assemble all sections into multi-line output."""
    stats_cache = load_json(CLAUDE_DIR / "stats-cache.json")

    lines = []

    env = build_env_section(stdin_data, config)
    if env:
        lines.append(env)

    ctx = build_context_section(stdin_data, config)
    if ctx:
        lines.append(ctx)

    usage = build_usage_section(stdin_data, stats_cache, config)
    if usage:
        lines.append(usage)

    pwd = build_pwd_section(stdin_data, config)
    if pwd:
        lines.append(pwd)

    return "\n".join(lines)


# ── Entry point ───────────────────────────────────────────────────────────────


def main():
    """Read stdin JSON, render status line, output to stdout."""
    try:
        raw = sys.stdin.read()
        if not raw.strip():
            stdin_data = {}
        else:
            stdin_data = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        stdin_data = {}

    config = load_config()
    output = build_status_line(stdin_data, config)

    # Prefix with ANSI reset and replace regular spaces with non-breaking spaces
    output = RESET + output.replace(" ", NBSP)
    print(output)


if __name__ == "__main__":
    main()
