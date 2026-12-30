"""Native MiniMax and Grok usage-only providers."""

from __future__ import annotations

import json

import pytest

from ccswap import grok, minimax
from ccswap.exceptions import ClaudeSwitchError


def test_minimax_parse_remains_uses_remaining_percent_and_ms_resets():
    payload = {
        "model_remains": [{
            "model_name": "general",
            "current_interval_remaining_percent": 99,
            "current_interval_used_percent": None,
            "end_time": 1798631764608,
            "current_weekly_remaining_percent": 91,
            "weekly_end_time": 1799135277432,
        }],
        "base_resp": {"status_code": 0},
    }
    usage = minimax.parse_remains(payload)
    assert usage["five_hour"]["pct"] == 1.0
    assert usage["seven_day"]["pct"] == 9.0
    assert usage["five_hour"]["resets_at"].endswith("Z")
    assert usage["seven_day"]["resets_at"].endswith("Z")


def test_minimax_provider_reads_env_token_and_lists(monkeypatch):
    payload = {
        "model_remains": [{
            "model_name": "general",
            "current_interval_remaining_percent": 99,
            "current_weekly_remaining_percent": 91,
        }]
    }
    seen = {}

    def fetch(token, region):
        seen["token"] = token
        seen["region"] = region
        return payload

    monkeypatch.setenv("MINIMAX_CODING_API_KEY", "sk-cp-test")
    provider = minimax.MiniMaxAccountSwitcher(fetcher=fetch)
    out = provider.list_payload()
    assert seen == {"token": "sk-cp-test", "region": "global"}
    row = out["accounts"][0]
    assert row["usageStatus"] == "ok"
    assert row["usage"]["fiveHour"]["pct"] == 1.0
    assert row["usage"]["sevenDay"]["pct"] == 9.0
    assert provider.accounts_snapshot().accounts[0].email == "MiniMax"


def test_minimax_rejects_missing_token_and_http_errors(monkeypatch, tmp_path):
    monkeypatch.delenv("MINIMAX_CODING_API_KEY", raising=False)
    monkeypatch.delenv("MINIMAX_API_KEY", raising=False)
    monkeypatch.setattr(minimax, "credential_path", lambda: tmp_path / "minimax.json")
    provider = minimax.MiniMaxAccountSwitcher(fetcher=lambda t, r: {})
    with pytest.raises(ClaudeSwitchError, match="token not found"):
        provider.list_payload()

    monkeypatch.setenv("MINIMAX_API_KEY", "bad")
    import urllib.error

    def reject(token, region):
        raise urllib.error.HTTPError("u", 401, "no", {}, None)

    provider = minimax.MiniMaxAccountSwitcher(fetcher=reject)
    with pytest.raises(ClaudeSwitchError, match="rejected"):
        provider.list_payload()


def test_grok_parse_billing_and_provider_reads_auth(tmp_path, monkeypatch):
    auth = tmp_path / "auth.json"
    auth.write_text(json.dumps({
        "https://auth.x.ai::id": {
            "key": "token-123",
            "email": "me@example.com",
            "auth_mode": "oidc",
            "team_id": "team-1",
        },
    }))
    monkeypatch.setenv("GROK_HOME", str(tmp_path))
    payload = {
        "config": {
            "creditUsagePercent": 1.0,
            "currentPeriod": {"start": "2026-12-27T03:49:03Z", "end": "2027-01-03T03:49:03Z"},
            "subscriptionTier": "SuperGrok Plus",
        }
    }
    seen = {}

    def fetch(token):
        seen["token"] = token
        return payload

    provider = grok.GrokAccountSwitcher(fetcher=fetch)
    out = provider.list_payload()
    assert seen["token"] == "token-123"
    row = out["accounts"][0]
    assert row["email"] == "me@example.com"
    assert row["plan"] == {"label": "SuperGrok Plus"}
    assert row["usage"]["sevenDay"]["pct"] == 1.0
    assert row["usage"]["sevenDay"]["resetsAt"] == "2027-01-03T03:49:03Z"
    snapshot = provider.accounts_snapshot()
    assert snapshot.accounts[0].org_uuid == "team-1"


def test_grok_missing_auth_and_bad_billing(tmp_path, monkeypatch):
    monkeypatch.setenv("GROK_HOME", str(tmp_path))
    provider = grok.GrokAccountSwitcher(fetcher=lambda token: {})
    with pytest.raises(ClaudeSwitchError, match="grok login"):
        provider.list_payload()

    (tmp_path / "auth.json").write_text(json.dumps({"https://auth.x.ai::id": {"key": "t"}}))
    provider = grok.GrokAccountSwitcher(fetcher=lambda token: {"config": {}})
    with pytest.raises(ClaudeSwitchError, match="no usage data"):
        provider.list_payload()
