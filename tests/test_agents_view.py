import json
from datetime import datetime, timezone

from ccswap import agents_view

NOW = 1_000_000_000.0
WEEK = 7 * 86400


def _at(seconds):
    return datetime.fromtimestamp(NOW + seconds, timezone.utc).isoformat()


def test_half_a_week_on_day_one_is_draining_fast():
    assert agents_view.warning_for(50, _at(6 * 86400), WEEK, NOW).startswith("draining fast")


def test_even_spend_is_quiet_and_high_or_spent_is_not():
    assert agents_view.warning_for(50, _at(3 * 86400), WEEK, NOW) is None
    assert agents_view.warning_for(85, _at(3600), WEEK, NOW) == "85% used"
    assert agents_view.warning_for(100, None, None, NOW) == "used up"
    assert agents_view.warning_for(99, _at(-1), WEEK, NOW) is None


def test_fresh_cache_is_served_and_filtered(tmp_path, monkeypatch):
    cache = tmp_path / "agents.json"
    monkeypatch.setattr(agents_view.time, "time", lambda: NOW)
    cache.write_text(json.dumps({"schemaVersion": 1, "generatedAt": NOW, "providers": [
        {"id": "agy"}, {"id": "pi"}], "warnings": [{"provider": "pi"}]}))
    monkeypatch.setattr(agents_view, "collect", lambda only=None: (_ for _ in ()).throw(AssertionError))
    assert agents_view.cached(cache, only="agy") == {
        "schemaVersion": 1, "generatedAt": NOW, "providers": [{"id": "agy"}], "warnings": []}
