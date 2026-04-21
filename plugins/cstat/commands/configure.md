---
description: Customize cstat status line display options
argument-hint: [section] [on|off]
allowed-tools: [Read, Write, Edit]
---

# cstat:configure

Toggle display sections on/off and change settings for the cstat status line.

## Instructions

When this command is invoked:

### If no arguments provided ($ARGUMENTS is empty):

Show the current configuration by reading `${CLAUDE_PLUGIN_ROOT}/config/defaults.json`:

```
## cstat Display Configuration

Plan: Max

| Section | Status |
|---------|--------|
| Environment | on |
| Context bar | on |
| Usage/Limits | on |
| PWD/Git | on |

Rate Limits:
- 5h message limit: 250
- Weekly message limit: 4500

### Usage
/cstat:configure <section> <on|off>
/cstat:configure plan <plan_name>
/cstat:configure limits <5h|weekly> <number>

### Sections
- env, context, usage, pwd

### Examples
/cstat:configure usage off
/cstat:configure plan Pro
/cstat:configure pwd off
/cstat:configure limits 5h 150
/cstat:configure limits weekly 800
```

### If arguments are provided:

Parse `$ARGUMENTS` to determine the action:

1. **Toggle a section**: `<section> <on|off>`
   - Map section names to config keys:
     - `env` -> `showEnv`
     - `context` -> `showContext`
     - `usage` -> `showUsage`
     - `pwd` -> `showPwd`
   - Read the config file, update the relevant key, write it back

2. **Change plan name**: `plan <name>`
   - Update the `plan` field in defaults.json
   - Available plans: `Max`, `Pro`

3. **Change rate limits**: `limits <window> <number>`
   - `limits 5h <number>` -> update `limits.5h_messages`
   - `limits weekly <number>` -> update `limits.weekly_messages`
   - Validate that the number is a positive integer

After any change, show the updated configuration table and remind the user the change takes effect on the next status line refresh (no restart needed).

## Notes

- Edit `${CLAUDE_PLUGIN_ROOT}/config/defaults.json` directly
- Validate section names - show an error for unrecognized names
- The `on`/`off` values map to `true`/`false` in the JSON config
