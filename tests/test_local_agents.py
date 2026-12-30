import json
import subprocess
from datetime import datetime, timezone

import pytest

from ccswap import agy, local_agents


def _done(stdout, code=0):
    return subprocess.CompletedProcess([], code, stdout, "")


def _turn(provider, at, **message):
    return json.dumps({
        "type": "message",
        "timestamp": datetime.fromtimestamp(at, timezone.utc).isoformat(),
        "message": {"role": "assistant", "provider": provider,
                    "usage": {"input": 100, "output": 10, "cacheRead": 999}, **message},
    })


def test_pi_sessions_are_summed_per_window(tmp_path):
    now = 1_000_000_000.0
    session = tmp_path / "proj" / "a.jsonl"
    session.parent.mkdir()
    session.write_text("\n".join([
        _turn("zai", now - 60, stopReason="error", errorMessage="429 rate limit"),
        _turn("zai", now - 6 * 3600),
        _turn("zai", now - 30 * 86400),
        "not json",
    ]))
    import os
    os.utime(session, (now, now))
    five, day, week = local_agents.read_pi_sessions(tmp_path, now)["zai"]
    assert (five["requests"], five["tokens"], five["quotaErrors"]) == (1, 110, 1)
    assert (day["requests"], week["requests"]) == (2, 2)


def test_pi_rows_never_carry_a_quota(tmp_path, monkeypatch):
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(tmp_path))
    ready = {"zai": "ready", "openai": "invalid"}
    pi = local_agents.PiUsage(runner=lambda argv: _done(ready.get(argv[4], "not_ready")))
    rows = pi.list_payload()["accounts"]
    assert [(r["email"], r["auth"]) for r in rows] == [("openai", "invalid"), ("zai", "ready")]
    assert all(r["usage"] is None and r["windows"] == [] for r in rows)


def test_opencode_groups_models_by_provider():
    model = {"model": {"providerID": "zai"}, "steps": 2, "tokens": {"input": 5, "output": 1}}
    opencode = local_agents.OpenCodeUsage(
        runner=lambda argv: _done(json.dumps({"models": [model, model]})))
    (row,) = opencode.list_payload()["accounts"]
    assert row["email"] == "zai" and row["usage"] is None
    assert row["localUsage"][0] == {"label": "today", "requests": 4, "tokens": 12}


@pytest.mark.native_agy_usage
def test_agy_reports_its_own_login_when_nothing_is_saved(monkeypatch, tmp_path):
    bucket = {"id": "gemini-weekly", "name": "Weekly", "window": "weekly",
              "remaining_fraction": 0.11, "reset_time": "2099-01-07T00:00:00Z"}
    document = {"status": "SUCCESS", "command": {"name": "usage", "data": {
        "groups": [{"name": "Gemini Models", "buckets": [bucket]}]}}}
    monkeypatch.setattr(agy, "resolve_cli", lambda: "agy")
    monkeypatch.setattr(agy.spawn, "run", lambda *a, **k: _done(json.dumps(document)))
    switcher = agy.AgyAccountSwitcher()
    switcher.sequence_file = tmp_path / "accounts.json"
    (row,) = switcher.list_payload()["accounts"]
    assert (row["number"], row["managed"], row["usageStatus"]) == (0, False, "ok")
    assert round(row["windows"][0]["pct"]) == 89
