from __future__ import annotations

from precise_macro.config import Config
from precise_macro.models import Phase, TokenDetection, Zone
from precise_macro.planner import TokenPriorityAI
from precise_macro.state import RedBoostState


def make_cfg(state: dict | None = None, **boost):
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


def det(key: str, x: int = 400, y: int = 300, track_id: int = 1, conf: float = 0.92) -> TokenDetection:
    return TokenDetection(key, conf, x, y, 46, 46, track_id=track_id)


def by_key(scored):
    return {item.spec.key: item for item in scored}


def test_boost_tokens_are_held_until_xflame_is_synced():
    cfg = make_cfg(
        {
            "boost_count": 29,
            "battle_count": 23,
            "field_marks": [22.0] * 5,
        }
    )
    st = make_state(cfg, 100.0)
    ai = TokenPriorityAI(cfg)
    world = st.snapshot(100.1, 0.1)

    scored = ai.rank(
        [det("red_boost", 400, 300, 1), det("target_practice", 500, 300, 2)],
        world,
        roi_center=(480, 270),
        roi_size=(900, 450),
    )
    items = by_key(scored)
    assert items["red_boost"].hold is True
    assert "hold boost" in items["red_boost"].reason
    assert items["target_practice"].hold is False
    assert "X-Flame" in items["target_practice"].reason
    chosen = ai.choose_best(scored)
    assert chosen is not None and chosen.spec.key == "target_practice"

    # Two Target Practice tokens count as battle tokens: 23 -> 24 -> X-Flame fires.
    st.apply_pickup("target_practice", 100.2)
    st.apply_pickup("target_practice", 100.3)
    assert st.last_xflame_at == 100.3
    world = st.snapshot(100.4, 0.4)
    scored = ai.rank([det("red_boost", 400, 300, 3), det("inferno", 500, 300, 4)], world)
    items = by_key(scored)
    assert items["red_boost"].hold is False
    assert "TRIGGER Scorch" in items["red_boost"].reason
    chosen = ai.choose_best(scored)
    assert chosen is not None and chosen.spec.key == "red_boost"

    # Picking that boost token triggers Scorch, paired with X-Flame.
    st.apply_pickup("red_boost", 100.4)
    assert st.snapshot(100.5, 0.5).phase == Phase.SCORCH
    events = st.drain_events()
    start = [e for e in events if e["kind"] == "scorch_start"]
    assert start and start[0]["xflame_synced"] is True


def test_battle_tokens_are_held_when_xflame_is_ready_and_scorch_is_close():
    ai = TokenPriorityAI(make_cfg({"boost_count": 27, "battle_count": 24, "field_marks": [22.0] * 5}))
    st = make_state(make_cfg({"boost_count": 27, "battle_count": 22, "field_marks": [22.0] * 5}), 100.0)
    # Reach 24 battle tokens, then inspect state with battle_count 24 via start_state below.
    cfg = make_cfg({"boost_count": 27, "battle_count": 24, "field_marks": [22.0] * 5})
    st = make_state(cfg, 100.0)
    ai = TokenPriorityAI(cfg)
    world = st.snapshot(100.1, 0.1)
    scored = ai.rank([det("inferno", 400, 300, 1), det("red_boost", 500, 300, 2)], world)
    items = by_key(scored)
    assert items["inferno"].hold is True
    assert "hold battle token" in items["inferno"].reason
    assert items["red_boost"].hold is False
    chosen = ai.choose_best(scored)
    assert chosen is not None and chosen.spec.key == "red_boost"

    # When Scorch is still far away, the battle token is no longer held.
    far_cfg = make_cfg({"boost_count": 15, "battle_count": 24, "field_marks": [22.0] * 5})
    st_far = make_state(far_cfg, 100.0)
    far_scored = TokenPriorityAI(far_cfg).rank([det("inferno", 400, 300, 1)], st_far.snapshot(100.1, 0.1))
    far_item = by_key(far_scored)["inferno"]
    assert far_item.hold is False
    assert "hold battle token" not in far_item.reason


def test_marks_are_finished_before_scorch_triggers():
    cfg = make_cfg({"boost_count": 29, "battle_count": 24, "field_marks": []})
    st = make_state(cfg, 100.0)
    st.apply_pickup("inferno", 100.1)  # triggers X-Flame, paired with boost_count 29
    world = st.snapshot(100.3, 0.3)
    assert world.phase == Phase.SYNC
    assert world.xflame_started_this_cycle is True
    ai = TokenPriorityAI(cfg)
    scored = ai.rank(
        [det("red_boost", 300, 300, 1), det("target_practice", 420, 300, 2), det("precise_mark", 540, 300, 3)],
        world,
    )
    items = by_key(scored)
    assert items["red_boost"].hold is False
    assert "finish marks" in items["red_boost"].reason
    chosen = ai.choose_best(scored)
    assert chosen is not None
    assert chosen.spec.key in ("target_practice", "precise_mark")
    assert "mark" in chosen.reason.lower()


def test_delayed_buffs_are_held_until_scorch_and_smiley_needs_pink_petal():
    build_cfg = make_cfg({"boost_count": 10, "battle_count": 5})
    st = make_state(build_cfg, 100.0)
    ai = TokenPriorityAI(build_cfg)
    scored = ai.rank(
        [det("smiley", 300, 300, 1), det("inspire", 400, 300, 2), det("bear_morph", 500, 300, 3), det("coconut_combo", 600, 300, 4)],
        st.snapshot(100.1, 0.1),
    )
    for item in scored:
        assert item.hold is True, item.spec.key
    assert ai.choose_best(scored) is None
    smiley = by_key(scored)["smiley"]
    assert "Pink Petal" in smiley.reason

    scorch_base = {
        "scorch_active_s": 30.0,
        "boost_count": 0,
        "battle_count": 0,
        "field_marks": [22.0] * 5,
    }
    cfg_no_pink = make_cfg(dict(scorch_base))
    st = make_state(cfg_no_pink, 100.0)
    ai = TokenPriorityAI(cfg_no_pink)
    scored = ai.rank(
        [det("smiley", 300, 300, 1), det("inspire", 400, 300, 2), det("coconut_combo", 600, 300, 4)],
        st.snapshot(100.1, 0.1),
    )
    items = by_key(scored)
    assert items["smiley"].hold is True
    assert "wait for Pink Petal" in items["smiley"].reason
    assert items["inspire"].hold is False
    assert items["coconut_combo"].hold is False
    chosen = ai.choose_best(scored)
    assert chosen is not None and chosen.spec.key != "smiley"

    state_with_pink = dict(scorch_base)
    state_with_pink["buffs"] = {"pink_petal": {"active": True, "stacks": 1, "remaining_s": 25.0}}
    cfg_pink = make_cfg(state_with_pink)
    st = make_state(cfg_pink, 100.0)
    ai = TokenPriorityAI(cfg_pink)
    scored = ai.rank(
        [det("smiley", 300, 300, 1), det("inspire", 400, 300, 2), det("coconut_combo", 600, 300, 4)],
        st.snapshot(100.1, 0.1),
    )
    items = by_key(scored)
    assert items["smiley"].hold is False
    assert "Smiley lineup inside Scorch" in items["smiley"].reason
    chosen = ai.choose_best(scored)
    assert chosen is not None and chosen.spec.key == "smiley"


def test_tokens_inside_target_zones_are_avoided_during_scorch():
    cfg = make_cfg({"scorch_active_s": 30.0, "boost_count": 0, "battle_count": 0, "field_marks": [22.0] * 5})
    st = make_state(cfg, 100.0)
    ai = TokenPriorityAI(cfg)
    world = st.snapshot(100.1, 0.1, zones=(Zone(300, 300, 40, kind="target"),))
    inside = det("red_boost", 280, 280, 1)  # centre (303, 303), inside the zone
    outside = det("red_boost", 700, 300, 2)
    scored = ai.rank([inside, outside], world, roi_center=(480, 270), roi_size=(900, 450))
    vs_inside = [s for s in scored if s.detection is inside][0]
    vs_outside = [s for s in scored if s.detection is outside][0]
    assert vs_inside.hold is True
    assert vs_inside.reason.startswith("AVOID target zone")
    assert vs_outside.hold is False
    assert vs_inside.utility < vs_outside.utility - 500
    chosen = ai.choose_best(scored)
    assert chosen is not None and chosen.detection is outside


def test_disabled_tokens_are_removed_from_planner():
    cfg = make_cfg({"boost_count": 10, "battle_count": 5}, disabled_tokens=["red_boost"])
    ai = TokenPriorityAI(cfg)
    assert "red_boost" not in ai.specs
    world = make_state(cfg, 100.0).snapshot(100.1, 0.1)
    scored = ai.rank([det("red_boost", 300, 300, 1), det("inferno", 400, 300, 2)], world)
    assert [s.spec.key for s in scored] == ["inferno"]
