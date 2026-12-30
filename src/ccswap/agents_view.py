"""`ccswap agents`: the other agents' accounts, quota and warnings in one view.

A read-only view over each provider's existing ``list --json`` section, shared by
the harness mods so they all show the same numbers and warn on the same rule.
Claude Code is left out: ``list`` and the Claude mod already cover it.
"""

from __future__ import annotations

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any

from ccswap import paths
from ccswap.fsutil import atomic_write_text
from ccswap.masking import mask_email

SCHEMA_VERSION = 1
CACHE_SECONDS = 180
_HIGH_PCT = 80.0
# Points of quota ahead of an even spend before a window counts as draining fast.
_AHEAD_PCT = 25.0


def warning_for(pct: float, resets_at: str | None, duration_s: int | None, now: float) -> str | None:
    """Why a window needs attention, or None.

    Compares what is used with how much of the window has passed, from the first
    minute on: a week half spent on its first day is the case to catch.
    """
    try:
        left = datetime.fromisoformat(str(resets_at).replace("Z", "+00:00")).timestamp() - now
    except ValueError:
        left = None
    if left is not None and left <= 0:
        return None  # already reset; the reading is stale
    if pct >= 100:
        return "used up"
    if left is not None and duration_s:
        elapsed = min(100.0, max(0.0, 100.0 * (1 - left / duration_s)))
        if pct - elapsed >= _AHEAD_PCT:
            return f"draining fast: {pct:.0f}% used, {elapsed:.0f}% into the window"
    return f"{pct:.0f}% used" if pct >= _HIGH_PCT else None


def _account(row: dict[str, Any], now: float) -> dict[str, Any]:
    name = str(row.get("alias") or row.get("email") or row.get("label") or row.get("number"))
    windows = []
    # A failed poll keeps the last good windows; `stale` says so.
    for window in row.get("windows") or ():
        pct = window.get("pct")
        if not isinstance(pct, (int, float)):
            continue
        windows.append({
            "label": window["label"], "pct": pct, "resetsAt": window.get("resetsAt"),
            "warn": warning_for(pct, window.get("resetsAt"), window.get("durationS"), now),
        })
    return {
        "name": mask_email(name) if "@" in name else name,
        "active": bool(row.get("active")),
        "status": row.get("usageStatus"),
        "stale": row.get("windowsSource") == "lastGood",
        "windows": windows,
        "localUsage": row.get("localUsage") or [],
        "note": row.get("note") or row.get("error") or row.get("lastError"),
        "source": row.get("source"),
    }


def _provider(spec, now: float) -> dict[str, Any]:
    entry: dict[str, Any] = {"id": spec.id, "label": spec.label, "accounts": [], "error": None}
    try:
        section = spec.factory(debug=False).list_payload()
        entry["accounts"] = [_account(row, now) for row in section.get("accounts") or ()]
        entry["error"] = section.get("error")
    except Exception as exc:  # one provider must not sink the others
        entry["error"] = str(exc) or type(exc).__name__
    return entry


def collect(only: str | None = None, now: float | None = None) -> dict[str, Any]:
    from ccswap import providers as registry

    now = time.time() if now is None else now
    specs = [s for pid, s in registry.PROVIDERS.items()
             if pid != "claude" and only in (None, pid)]
    with ThreadPoolExecutor(max_workers=3) as pool:
        entries = list(pool.map(lambda spec: _provider(spec, now), specs))
    # What needs attention first, then real quota: small panes show the top only.
    entries.sort(key=lambda p: (
        not any(w["warn"] for a in p["accounts"] for w in a["windows"]),
        not any(a["windows"] for a in p["accounts"]),
    ))
    return {
        "schemaVersion": SCHEMA_VERSION,
        "generatedAt": int(now),
        "providers": entries,
        "warnings": [
            {"provider": p["id"], "account": a["name"], "window": w["label"],
             "resetsAt": w["resetsAt"], "message": w["warn"]}
            for p in entries for a in p["accounts"] for w in a["windows"] if w["warn"]
        ],
    }


def cached(cache: Path, refresh: bool = False, only: str | None = None) -> dict[str, Any]:
    """The view, re-collected at most every few minutes across all callers."""
    if not refresh:
        try:
            document = json.loads(cache.read_text(encoding="utf-8"))
            if (document["schemaVersion"] == SCHEMA_VERSION
                    and time.time() - document["generatedAt"] < CACHE_SECONDS):
                if only:
                    for key, field in (("providers", "id"), ("warnings", "provider")):
                        document[key] = [e for e in document[key] if e[field] == only]
                return document
        except (OSError, ValueError, KeyError, TypeError):
            pass
    document = collect(only)
    if only is None:
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(cache, json.dumps(document))
        except OSError:
            pass  # only the cache is lost
    return document


def _short(tokens: int) -> str:
    for size, unit in ((1_000_000, "M"), (1_000, "k")):
        if tokens >= size:
            return f"{tokens / size:.1f}{unit}"
    return str(tokens)


def as_text(document: dict[str, Any]) -> str:
    lines = [f"! {w['provider']} {w['window']}: {w['message']}" for w in document["warnings"]]
    for provider in document["providers"]:
        if not provider["accounts"] and not provider["error"]:
            continue
        lines.append(provider["label"])
        if provider["error"]:
            lines.append(f"  unavailable: {provider['error']}")
        for account in provider["accounts"]:
            lines.append(f"  {account['name']}" + (" (stale)" if account["stale"] else ""))
            for w in account["windows"]:
                resets = f"  resets {w['resetsAt'][:16]}Z" if w["resetsAt"] else ""
                lines.append(f"    {w['label']}: {w['pct']:.0f}% used{resets}")
            if not account["windows"]:
                seen = ", ".join(f"{u['label']} {_short(u['tokens'])} tok/{u['requests']} req"
                                 for u in account["localUsage"])
                lines.append(f"    quota unavailable" + (f"; local: {seen}" if seen else ""))
    return "\n".join(lines)


def as_line(document: dict[str, Any]) -> str:
    """One status-line row: every warned window, else each account's fullest."""
    parts = []
    for provider in document["providers"]:
        for account in provider["accounts"]:
            warned = [w for w in account["windows"] if w["warn"]]
            shown = warned or sorted(account["windows"], key=lambda w: w["pct"])[-1:]
            parts += [f"{'! ' if w['warn'] else ''}{provider['id']} "
                      f"{w['label'].replace(' models', '').replace(' Models', '')} {w['pct']:.0f}%"
                      for w in shown]
    return " | ".join(parts) or "quota unavailable"


def command(argv: list[str], prog: str = "ccswap") -> None:
    from ccswap import providers as registry

    parser = argparse.ArgumentParser(
        prog=f"{prog} agents",
        description="Accounts, quota and warnings for the agents other than Claude Code.",
    )
    parser.add_argument("--provider", choices=[p for p in registry.PROVIDERS if p != "claude"])
    shape = parser.add_mutually_exclusive_group()
    shape.add_argument("--json", action="store_true")
    shape.add_argument("--line", action="store_true", help="One line, for a status line")
    parser.add_argument("--refresh", action="store_true", help="Ignore the cached reading")
    args = parser.parse_args(argv)
    document = cached(paths.get_backup_root() / "agents.json", args.refresh, args.provider)
    if args.json:
        print(json.dumps(document, indent=2))
    else:
        print(as_line(document) if args.line else as_text(document))
