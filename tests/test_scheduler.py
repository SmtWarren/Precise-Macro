from __future__ import annotations

from precise_macro.catalog import BUFFS
from precise_macro.config import Config, ScheduleItem
from precise_macro.models import BuffState, Phase, WorldState
from precise_macro.scheduler import BoostScheduler


def make_world(phase: Phase = Phase.BUILD, elapsed: float = 0.0, **kwargs) -> WorldState:
    world = WorldState(time=elapsed, elapsed=elapsed, phase=phase, buffs={key: BuffState() for key in BUFFS})
    for key, value in kwargs.items():
        setattr(world, key, value)
    return world


def active(key: str, stacks: int = 1, remaining: float = 30.0) -> BuffState:
    return BuffState(active=True, stacks=stacks, remaining_s=remaining, source="vision")


def test_at_schedule_runs_once_and_skips_unbound_items():
    item = ScheduleItem(name="glitter_1", key="1", when="at", at_s=5.0, buff="field_boost")
    unbound = ScheduleItem(name="unbound", key=None, when="at", at_s=0.0)
    scheduler = BoostScheduler(Config(), [unbound, item])

    assert scheduler.update(make_world(elapsed=0.0), cycle_id=0) is None  # unbound is skipped
    assert scheduler.update(make_world(elapsed=4.9), cycle_id=0) is None
    action = scheduler.update(make_world(elapsed=5.0), cycle_id=0)
    assert action is not None
    assert (action.kind, action.key, action.name) == ("key", "1", "glitter_1")
    assert action.presses == 1
    assert action.meta["buff"] == "field_boost"
    assert scheduler.update(make_world(elapsed=6.0), cycle_id=0) is None
    upcoming = scheduler.upcoming(make_world(elapsed=1.0))
    assert any("unbound" in text for text in upcoming)


def test_at_schedule_repeat_uses_gap():
    item = ScheduleItem(name="loaded_dice", key="2", when="at", at_s=1.0, repeat=2, repeat_gap_s=1.5)
    scheduler = BoostScheduler(Config(), [item])
    assert scheduler.update(make_world(elapsed=1.0), 0) is not None
    assert scheduler.update(make_world(elapsed=2.0), 0) is None
    assert scheduler.update(make_world(elapsed=2.5), 0) is not None
    assert scheduler.update(make_world(elapsed=10.0), 0) is None


def test_star_saw_schedule_presses_three_stingers_when_missing_and_respects_cooldown():
    item = ScheduleItem(
        name="star_saw",
        key="3",
        when="star_saw_missing",
        cooldown_s=31.0,
        presses=3,
        press_gap_s=0.1,
        min_elapsed_s=5.0,
        buff="star_saw",
    )
    scheduler = BoostScheduler(Config(), [item])
    assert scheduler.update(make_world(elapsed=4.0), 0) is None  # before min_elapsed
    action = scheduler.update(make_world(elapsed=5.0), 0)
    assert action is not None
    assert (action.key, action.presses, action.press_gap_s) == ("3", 3, 0.1)
    assert scheduler.update(make_world(elapsed=10.0), 0) is None  # cooldown
    action = scheduler.update(make_world(elapsed=36.0), 0)
    assert action is not None and action.presses == 3

    active_saw = make_world(elapsed=100.0)
    active_saw.buffs["star_saw"] = active("star_saw")
    fresh = BoostScheduler(Config(), [item])
    assert fresh.update(active_saw, 0) is None


def test_scorch_start_schedule_fires_once_per_cycle_within_window():
    item = ScheduleItem(name="jelly_beans", key="4", when="scorch_start", max_per_boost=1, buff="jelly_beans")
    scheduler = BoostScheduler(Config(), [item])
    late = make_world(Phase.SCORCH, 5.0, scorch_elapsed_s=4.0)
    assert scheduler.update(late, 0) is None  # outside scorch_start_window_s (3s)

    world = make_world(Phase.SCORCH, 1.0, scorch_elapsed_s=0.5)
    action = scheduler.update(world, cycle_id=1)
    assert action is not None and action.key == "4"
    assert scheduler.update(world, cycle_id=1) is None  # already used this cycle
    world2 = make_world(Phase.SCORCH, 61.0, scorch_elapsed_s=0.5)
    assert scheduler.update(world2, cycle_id=2) is not None


def test_sync_lineup_waits_for_marks_xflame_and_pink_petal():
    item = ScheduleItem(
        name="festive_beans",
        key="5",
        when="sync_lineup",
        requires_pink_petal=True,
        max_per_boost=1,
        cooldown_s=7200.0,
        buff="festive_blessing",
    )
    scheduler = BoostScheduler(Config(), [item])
    world = make_world(Phase.SYNC, 70.0, field_marks=(20.0,) * 5, xflame_started_this_cycle=True)
    assert scheduler.update(world, cycle_id=0) is None  # no Pink Petal

    world.buffs["pink_petal"] = active("pink_petal", remaining=25.0)
    action = scheduler.update(world, cycle_id=0)
    assert action is not None and action.key == "5"
    assert scheduler.update(world, cycle_id=0) is None  # max_per_boost for this cycle

    no_x = make_world(Phase.SYNC, 70.0, field_marks=(20.0,) * 5, xflame_started_this_cycle=False)
    no_x.buffs["pink_petal"] = active("pink_petal", remaining=25.0)
    assert BoostScheduler(Config(), [item]).update(no_x, cycle_id=0) is None

    no_marks = make_world(Phase.SYNC, 5.0, field_marks=(20.0,) * 2, xflame_started_this_cycle=True, sync_elapsed_s=4.0)
    no_marks.buffs["pink_petal"] = active("pink_petal", remaining=25.0)
    assert BoostScheduler(Config(), [item]).update(no_marks, cycle_id=0) is None


def test_disabled_schedule_items_never_fire():
    item = ScheduleItem(name="glitter_1", key="1", when="at", at_s=0.0, enabled=False)
    scheduler = BoostScheduler(Config(), [item])
    assert scheduler.update(make_world(elapsed=0.0), 0) is None
    assert scheduler.upcoming(make_world(elapsed=0.0)) == []
