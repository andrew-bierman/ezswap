"""Agent quota warnings on the ``ccswap statusline`` account line."""

from __future__ import annotations

import json
import time

import pytest

from ccswap import statusline

WARNING = {"label": "Gemini Models · weekly", "pct": 89.3, "resetsAt": None, "warn": "89% used"}


def _root(tmp_path, *windows, age=0.0):
    document = {"generatedAt": time.time() - age, "providers": [
        {"id": "agy", "accounts": [{"windows": list(windows)}]},
    ]}
    (tmp_path / "agents.json").write_text(json.dumps(document), encoding="utf-8")
    return tmp_path


def _render(root, **kwargs):
    data = {"model": {"display_name": "M"}, "workspace": {"current_dir": str(root)}}
    return statusline._ANSI.sub("", statusline.render(data, backup_root=root, **kwargs))


def test_warned_windows_show_compactly(tmp_path, monkeypatch):
    monkeypatch.delenv("COLUMNS", raising=False)
    calm = {"label": "5h", "pct": 3, "resetsAt": None, "warn": None}
    out = _render(_root(tmp_path, WARNING, WARNING, calm))
    assert "! agy Gemini 7d 89% +1" in out


@pytest.mark.parametrize("columns, shown", [(20, "! agy 89%"), (60, "! agy Gemini 7d 89%")])
def test_narrow_lines_take_the_shorter_form(tmp_path, monkeypatch, columns, shown):
    monkeypatch.setenv("COLUMNS", str(columns))
    assert shown in _render(_root(tmp_path, WARNING)).splitlines()


@pytest.mark.parametrize("window, age, agents", [
    (WARNING, 3600.0, True),
    (dict(WARNING, resetsAt="2000-01-01T00:00:00Z"), 0.0, True),
    (dict(WARNING, warn=None), 0.0, True),
    (WARNING, 0.0, False),
])
def test_stale_reset_calm_or_off_shows_nothing(tmp_path, window, age, agents):
    assert "!" not in _render(_root(tmp_path, window, age=age), agents=agents)
