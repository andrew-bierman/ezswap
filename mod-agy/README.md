# ccswap in Antigravity (agy)

agy plugins cannot draw anything in the CLI (no commands, panels or notices), so
there is no plugin here. agy's own status line can run a command, which gives a
quota line with warnings marked `!`.

Add this to `~/.gemini/antigravity-cli/settings.json`, using the absolute path
from `which ccswap`:

```json
{ "statusLine": { "type": "command", "command": "/home/you/.local/bin/ccswap agents --line", "stack_with_default": true } }
```

To try it for one session without saving it, pass the same JSON to `agy --settings`.
It redraws when the agent's state changes, not on a timer. `/usage` in agy still
shows agy's own quota in full.
