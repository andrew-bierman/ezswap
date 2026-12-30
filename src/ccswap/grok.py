"""Grok (grok.com / Grok Build) subscription usage provider (read-only).

Reads the local Grok CLI auth file (``~/.grok/auth.json`` or ``$GROK_HOME``)
and queries the Grok CLI billing proxy for the weekly credit usage. No account
switching is supported.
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


PROVIDER_ID = "grok"
PROVIDER_LABEL = "Grok"

Fetcher = Callable[[str], Mapping[str, Any]]
_ENDPOINT = "https://cli-chat-proxy.grok.com/v1/billing?format=credits"
_OIDC_SCOPE_PREFIX = "https://auth.x.ai::"


def auth_path() -> Path:
    home = os.environ.get("GROK_HOME") or str(Path.home() / ".grok")
    return Path(home).expanduser() / "auth.json"


def _select_entry(root: Mapping[str, Any]) -> Mapping[str, Any] | None:
    oidc = legacy = None
    for scope, value in root.items():
        if not isinstance(value, dict):
            continue
        key = value.get("key")
        if not isinstance(key, str) or not key:
            continue
        if str(scope).startswith(_OIDC_SCOPE_PREFIX):
            oidc = value
        elif "/sign-in" in str(scope):
            legacy = value
    return oidc or legacy


def load_credentials() -> Mapping[str, Any]:
    path = auth_path()
    try:
        root = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise GrokError(f"Grok auth file not found at {path}; run `grok login` first") from exc
    except (OSError, ValueError) as exc:
        raise GrokError(f"Could not read Grok auth file {path}: {exc}") from exc
    if not isinstance(root, Mapping):
        raise GrokError(f"Malformed Grok auth file {path}")
    entry = _select_entry(root)
    if entry is None:
        raise GrokError("Grok auth file has no access token; run `grok login`")
    return entry


def _headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "x-xai-token-auth": "xai-grok-cli",
        "Accept": "application/json",
        "User-Agent": "ccswap",
    }


def _fetch_json(url: str, token: str) -> Mapping[str, Any]:
    request = urllib.request.Request(url, headers=_headers(token))
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.load(response)


def parse_billing(payload: Mapping[str, Any]) -> tuple[dict[str, Any], str | None]:
    config = payload.get("config")
    if not isinstance(config, Mapping):
        raise GrokError("Grok billing response is malformed")
    percent = config.get("creditUsagePercent")
    if not isinstance(percent, (int, float)) or isinstance(percent, bool):
        percent = None
    period = config.get("currentPeriod") if isinstance(config.get("currentPeriod"), Mapping) else {}
    resets_at = period.get("end") or config.get("billingPeriodEnd")
    if percent is None and not resets_at:
        raise GrokError("Grok billing response has no usage data")
    window: dict[str, Any] = {
        "pct": max(0.0, min(100.0, float(percent if percent is not None else 0.0)))
    }
    if isinstance(resets_at, str) and resets_at:
        window["resets_at"] = resets_at
    tier = config.get("subscriptionTier") or payload.get("subscriptionTier")
    return {"seven_day": window}, str(tier) if tier else None


class GrokError(ClaudeSwitchError):
    """Secret-free diagnostic for Grok quota reads."""


class GrokAccountSwitcher:
    """Read-only Grok usage provider using the native Grok CLI login."""

    def __init__(
        self,
        debug: bool = False,
        *,
        fetcher: Fetcher | None = None,
    ) -> None:
        self.debug = debug
        self._fetch_fn = fetcher or (lambda token: _fetch_json(_ENDPOINT, token))

    def _fetch(self) -> tuple[dict[str, Any], str, str, str, float]:
        entry = load_credentials()
        token = str(entry["key"])
        try:
            payload = self._fetch_fn(token)
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                raise GrokError("Grok rejected the saved login; run `grok login` again") from exc
            raise GrokError(f"Grok billing request failed (HTTP {exc.code})") from exc
        except (OSError, ValueError) as exc:
            raise GrokError(f"Grok billing request failed: {exc}") from exc
        usage, tier = parse_billing(payload if isinstance(payload, Mapping) else {})
        email = str(entry.get("email") or "Grok")
        plan = tier or str(entry.get("auth_mode") or "")
        now = time.time()
        return usage, email, plan, str(entry.get("team_id") or ""), now

    def accounts_snapshot(self, fetch: set[str] | None = None) -> AccountsSnapshot:
        del fetch
        usage, email, plan, team, now = self._fetch()
        org = f"Grok · {plan}" if plan else "Grok"
        snapshot = AccountSnapshot(
            number="1",
            email=email,
            org_name=org,
            org_uuid=team,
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
        usage, email, plan, _team, now = self._fetch()
        row: dict[str, Any] = {
            "number": 1,
            "email": email,
            "active": False,
            "disabled": False,
            "standby": False,
            **usage_row_fields(usage, usage_fetched_at=now, usage_age_s=0.0),
        }
        if plan:
            row["plan"] = {"label": plan}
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
        row = payload["accounts"][0]
        print(f"Grok: {row['email']}")
        window = (row.get("usage") or {}).get("sevenDay")
        if isinstance(window, dict):
            reset = f" resets {window['resetsAt']}" if window.get("resetsAt") else ""
            print(f"  weekly: {window.get('pct', 0):g}%{reset}")
        return payload

    def add_account(self) -> None:
        load_credentials()
        print(f"Using Grok login at {auth_path()}")

    def remove_account(self, identifier: str, assume_yes: bool = False) -> None:
        del identifier, assume_yes
        raise GrokError("Grok login is managed by the Grok CLI; run `grok logout` instead")
