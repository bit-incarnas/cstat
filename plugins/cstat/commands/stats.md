---
description: Show detailed Claude Code usage statistics
allowed-tools: [Read, Bash, Glob]
---

# cstat:stats

Display a detailed breakdown of Claude Code usage metrics.

## Instructions

When this command is invoked, read and analyze these data sources:

### 1. Read `~/.claude/stats-cache.json`

This file contains aggregate usage data with this structure:
- `dailyActivity[]` - Array of `{date, messageCount, sessionCount, toolCallCount}` per day
- `dailyModelTokens[]` - Array of `{date, tokensByModel: {model_id: count}}` per day
- `modelUsage{}` - Per-model lifetime totals: `{inputTokens, outputTokens, cacheReadInputTokens, cacheCreationInputTokens}`
- `totalSessions` - All-time session count
- `totalMessages` - All-time message count
- `longestSession` - `{sessionId, duration, messageCount, timestamp}`
- `firstSessionDate` - ISO timestamp of first session
- `hourCounts{}` - Message distribution by hour of day

### 2. Scan `~/.claude/projects/*/sessions-index.json`

Each file contains `{entries: [{sessionId, summary, messageCount, created, modified, gitBranch, projectPath}]}`.
Use these to show recent sessions with summaries.

### 3. Format and Display

Present the data in this format:

```
## Claude Code Usage Stats

### Overview
- Total messages: X,XXX across XX sessions
- First session: YYYY-MM-DD
- Longest session: XXX messages (Xh XXm)

### Model Usage
| Model | Input | Output | Cache Read | Cache Create |
|-------|-------|--------|------------|--------------|
| Opus 4.6 | XXk | XXk | XXM | XXM |
| Sonnet 4.5 | XXk | XXk | XXM | XXM |

### Daily Activity (last 7 days)
| Date | Messages | Sessions | Tool Calls |
|------|----------|----------|------------|
| 2026-02-06 | 775 | 2 | 137 |
| ... | ... | ... | ... |

### Recent Sessions (last 5)
- **Summary** (XX messages, branch, Xh ago)
- ...

### Activity by Hour
Show a simple text histogram of hourCounts data.
```

Use the `$ARGUMENTS` to filter if provided (e.g., `today`, `week`, a specific date).

## Notes

- Format all numbers with commas for readability
- Show token counts in human-readable form (k for thousands, M for millions)
- If stats-cache.json doesn't exist, tell the user Claude Code hasn't generated usage data yet
- Use model display names: claude-opus-4-6 -> "Opus 4.6", claude-sonnet-4-5-20250929 -> "Sonnet 4.5", etc.
