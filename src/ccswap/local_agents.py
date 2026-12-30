"""Usage-only providers for agents that expose no quota: Pi and opencode.

Neither tool reports a limit for the accounts it signs in to, so ``usage`` is
always unavailable. What can be measured is what this machine sent, taken from
each tool's own records. No credential file is opened: readiness comes from
``pi auth check``.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from ccswap.exceptions import ClaudeSwitchError
from ccswap.json_output import SCHEMA_VERSION, usage_row_fields
from ccswap.models import AccountSnapshot, AccountsSnapshot
from ccswap.usage_store import UsageEntry

_TIMEOUT_S = 30
_WINDOWS = (("5h", 5 * 3600), ("24h", 24 * 3600), ("7d", 7 * 24 * 3600))
# Pi providers worth listing even before they have a recorded session.
_PI_PROVIDERS = ("google-ai-ultra", "ghostcli", "minimax", "openai", "zai")
_QUOTA_ERROR = re.compile(r"\b429\b|\b402\b|quota|rate.?limit|insufficient.?balance", re.I)

Runner = Callable[[list[str]], "subprocess.CompletedProcess[str]"]


class LocalAgentError(ClaudeSwitchError):
    """Secret-free diagnostic for the local agent readers."""


class NotInstalled(LocalAgentError):
    """The tool is not on this machine: an empty section, not a failure."""



def _run(argv: list[str]) -> subprocess.CompletedProcess[str]:
    binary = shutil.which(argv[0])
    if binary is None:
        raise NotInstalled(f"{argv[0]} is not installed")
    try:
        return subprocess.run([binary, *argv[1:]], capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, timeout=_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError) as exc:
        raise LocalAgentError(f"{argv[0]} did not answer") from exc


class _LocalUsage:
    """What the two readers share: rows with no quota and no managed accounts."""

    provider_id = ""
    label = ""

    def __init__(self, debug: bool = False, *, runner: Runner | None = None) -> None:
        self.debug = debug
        self._run = runner or _run

    def _rows(self) -> list[dict[str, Any]]:
        raise NotImplementedError

    def list_payload(self, sort: str | None = None) -> dict[str, Any]:
        del sort
        try:
            rows = self._rows()
        except NotInstalled:
            rows = []
        accounts = [
            {"number": number, "email": row["name"], "active": False, "disabled": False,
             "standby": False, **usage_row_fields(None), **{k: v for k, v in row.items() if k != "name"}}
            for number, row in enumerate(rows, 1)
        ]
        return {"schemaVersion": SCHEMA_VERSION, "provider": self.provider_id,
                "activeAccountNumber": None, "accounts": accounts}

    def accounts_snapshot(self, fetch: set[str] | None = None) -> AccountsSnapshot:
        del fetch
        now = time.time()
        return AccountsSnapshot(None, tuple(
            AccountSnapshot(number=str(row["number"]), email=row["email"], org_name=self.label,
                            org_uuid="", is_active=False, kind="oauth", switchable=False,
                            usage=UsageEntry(last_error=row.get("note")))
            for row in self.list_payload()["accounts"]
        ), now)

    def status(self, json_output: bool = False) -> dict[str, Any]:
        return self.list_accounts(json_output=json_output)

    def usage_status(self, json_output: bool = False) -> dict[str, Any]:
        return self.list_accounts(json_output=json_output)

    def list_accounts(self, json_output: bool = False, sort: str | None = None) -> dict[str, Any]:
        payload = self.list_payload(sort)
        if json_output:
            print(json.dumps(payload, indent=2))
            return payload
        print(self.label)
        for row in payload["accounts"]:
            seen = "  ".join(f"{w['label']} {w['tokens']:,} tok" for w in row.get("localUsage", ()))
            print(f"  {row['email']}: quota unavailable  {seen}")
        return payload

    def add_account(self) -> None:
        raise LocalAgentError(f"{self.label} accounts are managed by the tool itself")

    def remove_account(self, identifier: str, assume_yes: bool = False,
                       shown: dict | None = None) -> None:
        del identifier, assume_yes, shown
        self.add_account()


def _pi_sessions_dir() -> Path:
    agent = os.environ.get("PI_CODING_AGENT_DIR")
    return (Path(agent) if agent else Path.home() / ".pi" / "agent") / "sessions"


def read_pi_sessions(root: Path, now: float) -> dict[str, list[dict[str, Any]]]:
    """Per-provider totals of the assistant turns in Pi's saved sessions."""
    totals: dict[str, list[dict[str, Any]]] = {}
    oldest = now - _WINDOWS[-1][1]
    for path in root.glob("*/*.jsonl"):
        try:
            if path.stat().st_mtime < oldest:
                continue
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                entry = json.loads(line)
                message = entry["message"]
                if message["role"] != "assistant" or not message.get("provider"):
                    continue
                at = datetime.fromisoformat(entry["timestamp"].replace("Z", "+00:00")).timestamp()
                usage = message.get("usage") or {}
                tokens = int(usage.get("input") or 0) + int(usage.get("output") or 0)
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
            windows = totals.setdefault(message["provider"], [
                {"label": label, "requests": 0, "tokens": 0, "quotaErrors": 0}
                for label, _ in _WINDOWS
            ])
            failed = message.get("stopReason") == "error" and _QUOTA_ERROR.search(
                str(message.get("errorMessage") or ""))
            for window, (_, span) in zip(windows, _WINDOWS):
                if at >= now - span:
                    window["requests"] += 1
                    window["tokens"] += tokens
                    window["quotaErrors"] += 1 if failed else 0
    return totals


class PiUsage(_LocalUsage):
    """One row per provider Pi is signed in to."""

    provider_id = "pi"
    label = "Pi"

    def _ready(self, name: str) -> str:
        result = self._run(["pi", "auth", "check", "--provider", name, "--no-refresh"])
        word = (result.stdout or "").strip().split("\n")[0]
        return word if word in ("ready", "not_ready", "invalid") else "unknown"

    def _rows(self) -> list[dict[str, Any]]:
        now = time.time()
        seen = read_pi_sessions(_pi_sessions_dir(), now)
        names = [*_PI_PROVIDERS, *sorted(set(seen) - set(_PI_PROVIDERS))]
        with ThreadPoolExecutor(max_workers=4) as pool:
            states = list(pool.map(self._ready, names))
        empty = [{"label": label, "requests": 0, "tokens": 0, "quotaErrors": 0} for label, _ in _WINDOWS]
        return [
            {"name": name, "auth": state, "localUsage": seen.get(name, empty),
             "source": "pi sessions on this machine",
             "note": "Pi reports no quota; --no-session runs are not counted"}
            for name, state in zip(names, states)
            if state != "not_ready" or name in seen
        ]


class OpenCodeUsage(_LocalUsage):
    """One row per provider in ``opencode stats``."""

    provider_id = "opencode"
    label = "OpenCode local"

    def _stats(self, days: int) -> dict[str, dict[str, int]]:
        result = self._run(["opencode", "stats", "--days", str(days), "--models", "--json",
                            "--standalone"])
        try:
            if result.returncode != 0:
                raise ValueError
            totals: dict[str, dict[str, int]] = {}
            for model in json.loads(result.stdout)["models"]:
                row = totals.setdefault(model["model"]["providerID"], {"requests": 0, "tokens": 0})
                row["requests"] += int(model["steps"])
                row["tokens"] += int(model["tokens"]["input"]) + int(model["tokens"]["output"])
        except (ValueError, KeyError, TypeError) as exc:
            raise LocalAgentError("opencode stats returned no readable JSON") from exc
        return totals

    def _rows(self) -> list[dict[str, Any]]:
        # 0 days is opencode's "today".
        today, week, month = self._stats(0), self._stats(7), self._stats(30)
        none = {"requests": 0, "tokens": 0}
        return [
            {"name": name,
             "localUsage": [{"label": label, **stats.get(name, none)}
                            for label, stats in (("today", today), ("7d", week), ("30d", month))],
             "source": "opencode stats",
             "note": "opencode reports no quota"}
            for name in sorted(month)
        ]
