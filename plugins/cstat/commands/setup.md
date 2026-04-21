---
description: Configure cstat status line in Claude Code settings
allowed-tools: [Read, Write, Edit, Bash]
---

# cstat:setup

Auto-configure the Claude Code status line to display live usage metrics.

## Instructions

When this command is invoked:

1. **Detect Python path** by running `which python3` via Bash. Store the full path.

2. **Read current settings** from `~/.claude/settings.json`. If the file doesn't exist or is empty/`{}`, start with an empty object.

3. **Generate the statusLine command string**:
   ```
   <python3_path> <plugin_root>/scripts/statusline.py
   ```
   Where `<plugin_root>` is: `${CLAUDE_PLUGIN_ROOT}` resolved to the absolute path of this plugin's root directory (parent of `.claude-plugin/`). Use the absolute path `$ARGUMENTS` if provided, otherwise use `${CLAUDE_PLUGIN_ROOT}`.

4. **Show the user** what will be added. Claude Code's current schema requires `statusLine` to be an **object**, not a string:
   ```json
   {
     "statusLine": {
       "type": "command",
       "command": "<python3_path> ${CLAUDE_PLUGIN_ROOT}/scripts/statusline.py"
     }
   }
   ```

5. **Ask for confirmation** before modifying settings.json.

6. **Apply the setting** by merging the `statusLine` object into the existing settings.json. Do NOT overwrite other settings.

7. **Verify** by reading back settings.json and confirming `statusLine` is present as an object with `type` and `command` fields.

8. **Tell the user** to restart Claude Code for the status line to appear.

## Important Notes

- Never overwrite existing settings - only merge the `statusLine` key
- `statusLine` must be an object of the form `{"type": "command", "command": "..."}`. The old bare-string form (`"statusLine": "python3 ..."`) is rejected by current Claude Code's schema validator — `/doctor` will flag it as "Expected object, but received string".
- If `statusLine` is already set, show the current value and ask if they want to replace it. If the existing value is a string, offer to migrate it to the object form.
- Use the absolute path to python3 to avoid PATH issues
- The script path must be absolute, not relative
