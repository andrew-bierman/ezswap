"""MiniMax subscription usage provider (read-only).

Reads the MiniMax token-plan remains API using the token in
``MINIMAX_CODING_API_KEY`` / ``MINIMAX_API_KEY`` or the provider credential file
``<backup-root>/providers/minimax.json``. No account switching is supported.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import time
from typing import Any, Callable, Mapping
import urllib.error
import urllib.request

from ccswap.exceptions import ClaudeSwitchError
from ccswap.json_output import SCHEMA_VERSION, usage_row_fields
from ccswap.models import AccountSnapshot, AccountsSnapshot
from ccswap.usage_store import UsageEntry


PROVIDER_ID = "minimax"
PROVIDER_LABEL = "MiniMax"

Fetcher = Callable[[str, str], Mapping[str, Any]]
_REGIONS = {
    "global": "https://api.minimax.io",
    "cn": "https://api.minimaxi.com",
}
_REMAINS_PATH = "/v1/token_plan/remains"


def credential_path() -> Path:
    config_home = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(config_home) / "ccswap" / "providers" / "minimax.json"


def load_api_key() -> str | None:
    for name in ("MINIMAX_CODING_API_KEY", "MINIMAX_API_KEY"):
        value = (os.environ.get(name) or "").strip()
        if value:
            return value
    try:
        data = json.loads(credential_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if isinstance(data, dict):
        value = data.get("apiKey")
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _iso_from_ms(value: Any) -> str | None:
    try:
        millis = float(value)
    except (TypeError, ValueError):
        return None
    if millis <= 0:
        return None
    from datetime import datetime, timezone

    return datetime.fromtimestamp(millis / 1000.0, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def _number(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if isinstance(value, str) and value.strip().endswith("%"):
        try:
            return float(value.strip()[:-1])
        except ValueError:
            return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _window(row: Mapping[str, Any], *, weekly: bool) -> dict[str, Any] | None:
    prefix = "current_weekly" if weekly else "current_interval"
    remaining = _number(row.get(f"{prefix}_remaining_percent"))
    used = _number(row.get(f"{prefix}_used_percent"))
    if used is None:
        if remaining is None:
            return None
        used = 100.0 - remaining
    window: dict[str, Any] = {"pct": max(0.0, min(100.0, used))}
    reset = _iso_from_ms(
        row.get("weekly_end_time" if weekly else "end_time")
    )
    if reset:
        window["resets_at"] = reset
    return window


def parse_remains(payload: Mapping[str, Any]) -> dict[str, Any]:
    rows = payload.get("model_remains")
    if not isinstance(rows, list) or not rows:
        raise MiniMaxError("MiniMax returned no quota data")
    row = next(
        (entry for entry in rows if isinstance(entry, dict) and entry.get("model_name") == "general"),
        rows[0],
    )
    if not isinstance(row, dict):
        raise MiniMaxError("MiniMax returned malformed quota data")
    usage: dict[str, Any] = {}
    interval = _window(row, weekly=False)
    weekly = _window(row, weekly=True)
    if interval:
        usage["five_hour"] = interval
    if weekly:
        usage["seven_day"] = weekly
    if not usage:
        raise MiniMaxError("MiniMax returned no quota windows")
    return usage


def _default_fetch(api_key: str, region: str) -> Mapping[str, Any]:
    base = _REGIONS.get(region, _REGIONS["global"])
    request = urllib.request.Request(
        base + _REMAINS_PATH,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Accept": "application/json",
            "Content-Type": "application/json",
            "MM-API-Source": "ccswap",
        },
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.load(response)


class MiniMaxError(ClaudeSwitchError):
    """Secret-free diagnostic for MiniMax quota reads."""


class MiniMaxAccountSwitcher:
    """Read-only MiniMax usage provider using the token-plan remains API."""

    def __init__(
        self,
        debug: bool = False,
        *,
        fetcher: Fetcher | None = None,
    ) -> None:
        self.debug = debug
        self._fetch_fn = fetcher or _default_fetch

    def _fetch(self) -> tuple[dict[str, Any], float]:
        token = load_api_key()
        if not token:
            raise MiniMaxError(
                "MiniMax API token not found; set MINIMAX_CODING_API_KEY/MINIMAX_API_KEY "
                f"or run `ccswap minimax add` to save it in {credential_path()}"
            )
        region = (os.environ.get("MINIMAX_API_REGION") or "global").strip().lower()
        try:
            payload = self._fetch_fn(token, region)
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403) and region == "global":
                try:
                    payload = self._fetch_fn(token, "cn")
                except Exception as retry_exc:
                    raise MiniMaxError("MiniMax rejected the API token") from retry_exc
            elif exc.code in (401, 403):
                raise MiniMaxError("MiniMax rejected the API token") from exc
            else:
                raise MiniMaxError(f"MiniMax usage request failed (HTTP {exc.code})") from exc
        except (OSError, ValueError) as exc:
            raise MiniMaxError(f"MiniMax usage request failed: {exc}") from exc
        if not isinstance(payload, Mapping):
            raise MiniMaxError("MiniMax returned malformed usage output")
        return parse_remains(payload), time.time()

    def accounts_snapshot(self, fetch: set[str] | None = None) -> AccountsSnapshot:
        del fetch
        usage, now = self._fetch()
        snapshot = AccountSnapshot(
            number="1",
            email="MiniMax",
            org_name="MiniMax",
            org_uuid="",
            is_active=False,
            kind="oauth",
            switchable=False,
            usage=UsageEntry(last_good=usage, fetched_at=now, age_s=0.0),
        )
        return AccountsSnapshot(None, (snapshot,), now)

    def status(self, json_output: bool = False) -> dict[str, Any]:
        payload = self.list_payload()
        if json_output:
            print(json.dumps(payload, indent=2))
        return payload

    def usage_status(self, json_output: bool = False) -> dict[str, Any]:
        return self.status(json_output=json_output)

    def list_payload(self, sort: str | None = None) -> dict[str, Any]:
        del sort
        usage, now = self._fetch()
        row: dict[str, Any] = {
            "number": 1,
            "email": "MiniMax",
            "active": False,
            "disabled": False,
            "standby": False,
            **usage_row_fields(usage, usage_fetched_at=now, usage_age_s=0.0),
        }
        return {
            "schemaVersion": SCHEMA_VERSION,
            "provider": PROVIDER_ID,
            "activeAccountNumber": None,
            "accounts": [row],
        }

    def list_accounts(self, json_output: bool = False, sort: str | None = None) -> dict[str, Any]:
        payload = self.list_payload(sort=sort)
        if json_output:
            print(json.dumps(payload, indent=2))
            return payload
        print("MiniMax")
        usage = payload["accounts"][0].get("usage") or {}
        for key, label in (("fiveHour", "5h"), ("sevenDay", "7d")):
            window = usage.get(key)
            if isinstance(window, dict):
                reset = f" resets {window['resetsAt']}" if window.get("resetsAt") else ""
                print(f"  {label}: {window.get('pct', 0):g}%{reset}")
        return payload

    def add_account(self) -> None:
        token = load_api_key()
        if not token:
            raise MiniMaxError(
                "Set MINIMAX_CODING_API_KEY or MINIMAX_API_KEY, then run `ccswap minimax add` again"
            )
        path = credential_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"apiKey": token}, indent=2) + "\n", encoding="utf-8")
        try:
            path.chmod(0o600)
        except OSError:
            pass
        print(f"Saved MiniMax API token to {path}")

    def remove_account(self, identifier: str, assume_yes: bool = False) -> None:
        del identifier
        path = credential_path()
        if not path.exists():
            print("No MiniMax token file to remove")
            return
        if not assume_yes and input(f"Remove MiniMax token file {path}? [y/N] ").lower() != "y":
            return
        path.unlink(missing_ok=True)
        print("Removed MiniMax token file")
