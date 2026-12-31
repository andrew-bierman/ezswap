# ccswap mod for Claude Code

A Claude Code mod that shows your [ccswap](https://github.com/errhythm/ccswap) accounts inside the session. It reads everything from the `ccswap` CLI on your PATH (`ccswap list --json`), so install ccswap first (`uv tool install ccswap`).

<img src="../assets/mod-pane-claude.png" width="760" alt="The ccswap pane in Claude Code: each account's 5h and 7d usage bars, emails masked, with a key to switch to #2">

- `/ccswap` lists accounts with 5h and 7d usage. `/ccswap best`, `/ccswap next`, or `/ccswap <slot|email>` switches accounts. `/ccswap pane` (or `/ccswap agents`) opens the accounts pane, and `/ccswap refresh` re-reads usage. Each command answers right away, without starting a Claude turn.
- A toast appears when the active account changes. The mod polls every 60s, so it also catches switches made by `ccswap auto` or the menu bar.
- The pane opens with keyboard focus and has four tabs: `a` Accounts (5h and 7d bars for Claude, the slot's digit switches to it, with the other agents listed below), `x` Codex (the slot's digit switches; ccswap restarts Codex's background server when no Codex session is running, otherwise quit open sessions first), `h` History (recent switches from ccswap's log) and `s` Settings (`t` threshold, `5` 5h gate, `7` weekly gate, `f` Fable gate, `g` strategy, `w` binding windows, `l` statusline). `r` refreshes the open tab, Esc closes the pane.
- Nothing is drawn above the prompt unless you set `ccswap config set claude.band on`. Then a band appears there once any watched gate reaches its own threshold (5h, weekly, or a named model such as Fable; unset gates inherit `autoswitch.threshold`, default 90%). It names the account with the most room before a gate, and its button switches there. Typing that digit into an empty prompt presses it.

## Other agents

The Accounts tab also lists agy, Grok, MiniMax, Pi, opencode and the other providers in the same rows: a bar per quota window where a provider reports one, and `no quota reported` where it does not (Pi and opencode show the tokens sent from this machine instead). A window at 80% or more, or 25 points ahead of an even spend, gets a warning line with its reset time, a toast, and a short note on the `ccswap statusline` account line under the prompt (`claude.statuslineAgents`, on by default). Rows wrap to the pane's width. It reads `ccswap agents --json`; the same view draws in [Pi](../mod-pi), [opencode](../mod-opencode) and, as a status line, [agy](../mod-agy).

## Install

```
claude plugin marketplace add errhythm/ccswap
claude plugin install ccswap@ccswap
```

Or, inside a session: `/plugin install ccswap --marketplace errhythm/ccswap`.

After a switch, Claude Code can take about 30s to pick up the new login (macOS Keychain cache). If it doesn't, restart Claude Code.

## Develop

```
claude plugin validate mod
claude plugin test mod
claude --plugin-dir mod
```
