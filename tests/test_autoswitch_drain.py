"""The use-before-reset strategy (drainHours / drainThreshold), fake clock."""

from __future__ import annotations

from pathlib import Path

import pytest

from ccswap.autoswitch import NoSwitchEvent, PollEvent, SwitchEvent, TickOutcome
from ccswap.settings import AutoSwitchSettings, gate_thresholds
from tests.test_autoswitch import EngineHarness, _iso_at, _usage7

HOUR = 3600.0
HOME = "a@example.com"


def _ubr(**settings) -> AutoSwitchSettings:
    return AutoSwitchSettings(strategy="use-before-reset", **settings)


def _harness(temp_home: Path, *, active: int = 1, home: str | None = None, **settings):
    settings.setdefault("threshold", 95.0)
    settings.setdefault("strategy", "use-before-reset")
    settings.setdefault("cooldown_seconds", 0.0)
    h = EngineHarness(temp_home, home_account=home, **settings)
    h.seed(1, HOME)
    h.seed(2, "b@example.com")
    h.make_live(HOME if active == 1 else "b@example.com", active)
    data = h.switcher._get_sequence_data()
    data["activeAccountNumber"] = active
    h.switcher._write_json(h.switcher.sequence_file, data)
    return h


def _week(h, pct: float, hours: float, five: float = 10.0) -> dict:
    return _usage7(five, pct, _iso_at(h.clock.now + hours * HOUR))


def test_gate_rises_only_for_the_window_about_to_reset():
    gates = gate_thresholds(_ubr(threshold=95.0), now=0.0)
    usage = {
        "seven_day": {"pct": 96.0, "resets_at": _iso_at(23 * HOUR)},
        "scoped": [{"name": "Fable", "pct": 96.0, "resets_at": _iso_at(25 * HOUR)}],
    }
    drained = gates.for_usage(usage)
    assert drained.for_label("7d") == 99.0
    assert drained.for_label("Fable") == 95.0
    assert drained.for_label("5h") == 99.0


def test_a_higher_normal_gate_is_never_lowered():
    gates = gate_thresholds(
        _ubr(threshold=99.5, drain_threshold=99.0), now=0.0
    )
    assert gates.for_usage({"seven_day": {"resets_at": _iso_at(HOUR)}}) is gates


def test_past_reset_and_zero_hours_do_not_drain():
    usage = {"seven_day": {"resets_at": _iso_at(HOUR)}}
    past = gate_thresholds(_ubr(), now=2 * HOUR)
    assert past.for_usage(usage) is past
    off = gate_thresholds(_ubr(drain_hours=0.0), now=0.0)
    assert off.for_usage(usage) is off


def test_stays_on_an_expiring_account_past_the_normal_gate(temp_home):
    h = _harness(temp_home)
    outcome = h.tick_with_usage({"1": _week(h, 97, 10), "2": _week(h, 20, 100)})
    assert outcome is TickOutcome.NO_ACTION
    assert h.active_number() == 1
    poll = next(e for e in h.events if isinstance(e, PollEvent))
    assert poll.threshold == 99.0


def test_leaves_at_the_drain_gate(temp_home):
    h = _harness(temp_home)
    outcome = h.tick_with_usage({"1": _week(h, 99, 10), "2": _week(h, 20, 100)})
    assert outcome is TickOutcome.SWITCHED
    assert h.active_number() == 2


def test_outside_the_window_the_normal_gate_applies(temp_home):
    h = _harness(temp_home)
    outcome = h.tick_with_usage({"1": _week(h, 96, 30), "2": _week(h, 20, 100)})
    assert outcome is TickOutcome.SWITCHED


def test_the_clock_moving_into_the_window_raises_the_gate(temp_home):
    h = _harness(temp_home, active=2)
    usage = {"1": _week(h, 96, 30), "2": _week(h, 20, 100)}
    assert h.tick_with_usage(usage) is TickOutcome.NO_ACTION
    h.clock.advance(7 * HOUR)
    assert h.tick_with_usage(usage) is TickOutcome.SWITCHED
    assert h.active_number() == 1


def test_five_hour_gate_rises_with_an_expiring_week(temp_home):
    h = _harness(temp_home)
    outcome = h.tick_with_usage({"1": _week(h, 50, 10, five=96), "2": _week(h, 20, 100)})
    assert outcome is TickOutcome.NO_ACTION


def test_five_hour_gate_is_unchanged_otherwise(temp_home):
    h = _harness(temp_home)
    outcome = h.tick_with_usage({"1": _week(h, 50, 30, five=96), "2": _week(h, 20, 100)})
    assert outcome is TickOutcome.SWITCHED


def test_expiring_quota_outranks_home(temp_home):
    h = _harness(temp_home, active=1, home=HOME)
    outcome = h.tick_with_usage({"1": _week(h, 20, 100), "2": _week(h, 96, 10)})
    assert outcome is TickOutcome.SWITCHED
    assert h.active_number() == 2
    assert next(e for e in h.events if isinstance(e, SwitchEvent)).trigger == "consume-first"


def test_no_return_home_while_draining_then_returns(temp_home):
    h = _harness(temp_home, active=2, home=HOME)
    usage = {"1": _week(h, 20, 100), "2": _week(h, 96, 10)}
    assert h.tick_with_usage(usage) is TickOutcome.NO_ACTION
    assert any(isinstance(e, NoSwitchEvent) for e in h.events)
    usage["2"] = _week(h, 99, 10)
    assert h.tick_with_usage(usage) is TickOutcome.SWITCHED
    assert h.active_number() == 1


def test_home_is_kept_when_it_expires_first(temp_home):
    h = _harness(temp_home, active=1, home=HOME)
    outcome = h.tick_with_usage({"1": _week(h, 20, 5), "2": _week(h, 20, 10)})
    assert outcome is TickOutcome.NO_ACTION


@pytest.mark.parametrize("strategy", ["best", "consume-first"])
def test_other_strategies_have_no_drain_or_overflow(temp_home, strategy):
    gates = gate_thresholds(AutoSwitchSettings(strategy=strategy), now=0.0)
    assert gates.drain_gate is None
    h = _harness(temp_home, strategy=strategy)
    outcome = h.tick_with_usage({"1": _week(h, 97, 10), "2": _week(h, 20, 100)})
    assert outcome is TickOutcome.SWITCHED


def test_drain_off_keeps_home(temp_home):
    h = _harness(temp_home, active=1, home=HOME, drain_hours=0.0)
    outcome = h.tick_with_usage({"1": _week(h, 20, 100), "2": _week(h, 50, 10)})
    assert outcome is TickOutcome.NO_ACTION


def _overflow(temp_home, **kw):
    kw.setdefault("home", HOME)
    return _harness(temp_home, threshold=80.0, **kw)


def test_all_past_the_gate_stays_put_without_flapping(temp_home):
    h = _overflow(temp_home, active=2)
    for one, two in ((85, 82), (85, 90), (81, 95), (81, 98)):
        usage = {"1": _week(h, one, 120), "2": _week(h, two, 100)}
        h.tick_with_usage(usage)
        assert h.active_number() == 2, (one, two)
        h.clock.advance(600)
    assert not [e for e in h.events if isinstance(e, SwitchEvent)]


def test_all_past_the_gate_moves_to_the_one_with_room_at_the_ceiling(temp_home):
    h = _overflow(temp_home, active=2)
    usage = {"1": _week(h, 90, 100), "2": _week(h, 99, 120)}
    assert h.tick_with_usage(usage) is TickOutcome.SWITCHED
    assert h.active_number() == 1
    h.clock.advance(600)
    assert h.tick_with_usage(usage) is TickOutcome.NO_ACTION
    assert h.active_number() == 1


def test_all_past_the_five_hour_gate_uses_the_one_with_room(temp_home):
    h = _overflow(temp_home, active=1)
    usage = {"1": _week(h, 30, 100, five=99), "2": _week(h, 30, 120, five=88)}
    assert h.tick_with_usage(usage) is TickOutcome.SWITCHED
    assert h.active_number() == 2
    h.clock.advance(600)
    assert h.tick_with_usage(usage) is TickOutcome.NO_ACTION


def test_overflow_ends_when_an_account_recovers(temp_home):
    h = _overflow(temp_home, active=2)
    assert h.tick_with_usage({"1": _week(h, 10, 100), "2": _week(h, 90, 120)}) is TickOutcome.SWITCHED
    assert h.active_number() == 1


def test_all_past_the_gate_moves_once_to_the_sooner_reset(temp_home):
    h = _overflow(temp_home, active=2)
    usage = {"1": _week(h, 85, 100), "2": _week(h, 82, 120)}
    for _ in range(4):
        h.tick_with_usage(usage)
        h.clock.advance(600)
    assert h.active_number() == 1
    assert len([e for e in h.events if isinstance(e, SwitchEvent)]) == 1
