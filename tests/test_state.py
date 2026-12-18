from __future__ import annotations

import pytest

from precise_macro.catalog import BUFFS
from precise_macro.config import Config
from precise_macro.models import BuffObservation, Phase
from precise_macro.state import RedBoostState


def make_cfg(state: dict | None = None, **boost) -> Config:
    cfg = Config()
    cfg.schedules = []
    for key, value in boost.items():
        setattr(cfg.boost, key, value)
    cfg.start_state = state or {}
    cfg.validate()
    return cfg


def make_state(cfg: Config, now: float = 100.0) -> RedBoostState:
    st = RedBoostState(cfg, now)
    st.start(now)
    return st


def kinds(st: RedBoostState) -> list[str]:
    return [e["kind"] for e in st.events]


def test_scorch_triggers_on_the_boost_token_after_count_29():
    st = make_state(make_cfg({"boost_count": 27, "battle_count": 22}), 100.0)
    st.apply_pickup("red_boost", 100.1)
    assert st.boost_count == 28
    st.apply_pickup("red_boost", 100.2)
    assert st.boost_count == 29 and st.sync_started_at == 100.2

    world = st.snapshot(100.3, 0.3)
    assert world.phase == Phase.SYNC and world.scorch_ready is True
    st.apply_pickup("red_boost", 100.4)
    assert st.boost_count == 0
    assert st.buffs["scorching_star"].active is True
    assert "scorch_start" in kinds(st)
    assert "scorch_unsynced" in kinds(st)

    world = st.snapshot(100.5, 0.5)
    assert world.phase == Phase.SCORCH
    assert world.scorch_elapsed_s == pytest.approx(0.1, abs=0.02)

    after = st.snapshot(146.0, 46.0)
    assert after.phase == Phase.COOLDOWN
    assert after.buffs["scorching_star"].active is False
    assert "scorch_end" in kinds(st)


def test_scorch_cooldown_blocks_the_trigger_until_it_expires():
    st = make_state(
        make_cfg({"boost_count": 29, "battle_count": 0, "scorch_cooldown_s": 30.0, "field_marks": [22.0] * 5}),
        100.0,
    )
    world = st.snapshot(100.1, 0.1)
    assert world.scorch_ready is False and world.phase == Phase.COOLDOWN
    st.apply_pickup("red_boost", 100.2)
    assert st.boost_count == 29
    assert not st.buffs["scorching_star"].active

    world = st.snapshot(130.1, 30.1)
    assert world.scorch_ready is True and world.phase == Phase.SYNC
    st.apply_pickup("red_boost", 130.2)
    assert st.buffs["scorching_star"].active is True
    assert st.snapshot(130.3, 30.3).phase == Phase.SCORCH


def test_xflame_triggers_on_the_battle_token_after_count_24_and_honours_cooldown():
    st = make_state(make_cfg({"boost_count": 10, "battle_count": 22}), 100.0)
    st.apply_pickup("inferno", 100.1)
    assert st.battle_count == 23
    st.apply_pickup("inferno", 100.2)
    assert st.battle_count == 24
    st.apply_pickup("inferno", 100.3)
    assert st.battle_count == 0
    assert st.last_xflame_at == 100.3
    assert "xflame" in kinds(st)
    world = st.snapshot(100.4, 0.4)
    assert world.xflame_cooldown_s == pytest.approx(19.9, abs=0.05)

    # Tokens inside the 20 s cooldown do not count toward the next X-Flame.
    st.apply_pickup("inferno", 105.0)
    assert st.battle_count == 0
    st.apply_pickup("inferno", 120.4)
    assert st.battle_count == 1


def test_xflame_and_scorch_pair_when_triggered_within_the_sync_window():
    st = make_state(make_cfg({"boost_count": 28, "battle_count": 24, "field_marks": [22.0] * 5}), 100.0)
    st.apply_pickup("inferno", 100.5)  # 25th battle token -> X-Flame (boost_count is 28)
    assert st.last_xflame_at == 100.5
    st.apply_pickup("red_boost", 100.8)  # 29 -> enters sync and sees the recent X-Flame
    assert st.sync_xflame_at == 100.5
    world = st.snapshot(100.9, 0.9)
    assert world.phase == Phase.SYNC and world.xflame_started_this_cycle is True
    st.apply_pickup("red_boost", 101.2)  # trigger Scorch
    assert st.snapshot(101.3, 1.3).phase == Phase.SCORCH
    start = [e for e in st.events if e["kind"] == "scorch_start"][0]
    assert start["xflame_synced"] is True
    assert st.xflame_synced_with_scorch is True


def test_xflame_that_is_too_early_is_not_counted_for_scorch():
    st = make_state(make_cfg({"boost_count": 28, "battle_count": 24, "field_marks": [22.0] * 5}), 100.0)
    st.apply_pickup("inferno", 100.5)  # X-Flame now
    st.apply_pickup("red_boost", 102.0)  # age is 1.5s, inside the 2.5s window -> wait, still valid
    assert st.sync_xflame_at == 100.5
    # Let the pairing window expire before the boost token arrives.
    world = st.snapshot(104.0, 4.0)
    assert world.xflame_started_this_cycle is False
    assert "xflame_resync" in kinds(st)
    st.apply_pickup("red_boost", 104.2)
    start = [e for e in st.events if e["kind"] == "scorch_start"][0]
    assert start["xflame_synced"] is False
    assert st.snapshot(104.3, 4.3).phase == Phase.SCORCH
    assert st.xflame_synced_with_scorch is False


def test_late_xflame_inside_scorch_is_rescued():
    cfg = make_cfg({"boost_count": 29, "battle_count": 24, "field_marks": [22.0] * 5})
    st = make_state(cfg, 100.0)
    st.apply_pickup("red_boost", 100.1)  # unsynced Scorch starts
    assert st.xflame_synced_with_scorch is False
    assert st.snapshot(101.0, 1.0).phase == Phase.SCORCH
    # battle_count was 24 and cooldown is 0: the pickup fires a late X-Flame inside Scorch.
    st.apply_pickup("inferno", 101.5)
    assert st.xflame_synced_with_scorch is True
    xflame = [e for e in st.events if e["kind"] == "xflame"][-1]
    assert xflame["mode"] == "late_within_scorch"


def test_field_marks_cap_at_five_and_expire_their_precise_mark_buff():
    st = make_state(make_cfg({"boost_count": 5, "battle_count": 0}), 100.0)
    for i in range(6):
        st.apply_pickup("precise_mark", 100.1 + i * 0.05)
    world = st.snapshot(101.0, 1.0)
    assert len(world.field_marks) == 5
    pm = world.buff("precise_mark")
    # Five field marks can be active, but the Precise Mark buff itself caps at 3 stacks.
    assert pm.active is True
    assert pm.stacks == BUFFS["precise_mark"].max_stacks == 3

    world = st.snapshot(125.0, 25.0)
    assert len(world.field_marks) == 0
    assert world.buff("precise_mark").active is False

    # Refreshing the oldest mark keeps the count at 5.
    st.apply_pickup("precise_mark", 126.0)
    st.apply_pickup("precise_mark", 126.1)
    world = st.snapshot(126.2, 26.2)
    assert len(world.field_marks) == 2


def test_target_practice_procs_add_precision_stacks_and_field_marks():
    st = make_state(make_cfg({"boost_count": 5, "battle_count": 0}), 100.0)
    st.apply_target_all_hit(100.1)
    st.apply_target_all_hit(100.2)
    st.apply_precise_mark_from_target(100.3)
    world = st.snapshot(100.4, 0.4)
    precision = world.buff("precision")
    assert precision.active is True and precision.stacks == 2
    assert "precision_proc" in kinds(st)
    assert "precise_mark_proc" in kinds(st)
    assert len(world.field_marks) == 1
    st.apply_target_all_hit(100.5)
    assert st.buffs["precision"].stacks == 3


def test_vision_is_authoritative_for_buffs_it_can_see():
    st = make_state(make_cfg({"boost_count": 5, "battle_count": 0}), 100.0)
    st.apply_pickup("red_boost", 100.1)
    assert st.buffs["red_boost"].active is True

    st.update_observations(
        {"red_boost": BuffObservation("red_boost", True, stacks=10)},
        {"red_boost"},
        100.2,
    )
    world = st.snapshot(100.3, 0.3)
    assert world.buff("red_boost").active is True
    assert world.buff("red_boost").stacks == 10
    assert world.buff("red_boost").source == "vision"

    st.update_observations({}, {"red_boost"}, 100.4)
    world = st.snapshot(100.5, 0.5)
    assert world.buff("red_boost").active is False
    assert world.buff("red_boost").stacks == 0


def test_scorching_star_on_the_buff_bar_starts_and_ends_scorch():
    st = make_state(make_cfg({"boost_count": 15, "battle_count": 3}), 100.0)
    st.update_observations({"scorching_star": BuffObservation("scorching_star", True)}, {"scorching_star"}, 100.1)
    world = st.snapshot(100.2, 0.2)
    assert world.phase == Phase.SCORCH
    assert "scorch_start" in kinds(st)
    start = [e for e in st.events if e["kind"] == "scorch_start"][0]
    assert start["source"] == "vision"

    st.update_observations({}, {"scorching_star"}, 100.3)
    assert "scorch_end" in kinds(st)
    # Vision ended Scorch early, but the 60 s Scorch cooldown still runs.
    assert st.snapshot(100.4, 0.4).phase == Phase.COOLDOWN
    assert st.snapshot(161.0, 61.0).phase == Phase.BUILD
