# ccswap plugin for opencode (TUI)

`/ccswap` opens a dialog with the `ccswap agents` view. The prompt footer shows
one quota line, and a warning toast appears when a quota is draining fast. Needs
a `ccswap` with the `agents` command on PATH.

Add the folder's absolute path to `~/.config/opencode/cli.json`, and remove it to
uninstall:

```json
{ "plugins": ["/path/to/ezswap/mod-opencode"] }
```
