from __future__ import annotations

import cv2
import numpy as np

from precise_macro.config import Config
from precise_macro.models import TokenDetection
from precise_macro.sim import (
    _INITIAL_TOKENS,
    BUFF_STYLE,
    SimClock,
    SyntheticGame,
    ensure_demo_templates,
    make_demo_config,
)
from precise_macro.vision.buffbar import BuffBarReader
from precise_macro.vision.tokens import TemplateTokenDetector
from precise_macro.vision.tracker import TokenTracker
from precise_macro.vision.zones import CircleZoneDetector


def demo_frame(tmp_path):
    cfg = make_demo_config(Config(), str(tmp_path / "logs"), 10.0)
    root = tmp_path / "demo"
    templates_root = ensure_demo_templates(root)
    clock = SimClock(1000.0)
    game = SyntheticGame(cfg, templates_root, clock(), seed=11)
    game.clock = clock
    return cfg, root, game.grab()


def test_template_detector_finds_every_initial_token_with_the_right_key(tmp_path):
    cfg, root, frame = demo_frame(tmp_path)
    detector = TemplateTokenDetector(cfg.vision, root)
    dets = detector.detect(frame)
    assert len(dets) == len(_INITIAL_TOKENS) == 16
    for key, cx, cy, _scale in _INITIAL_TOKENS:
        matches = [d for d in dets if abs(d.cx - cx) <= 14 and abs(d.cy - cy) <= 14]
        assert matches, f"no detection near {key} at ({cx},{cy})"
        assert matches[0].key == key, f"wrong key near ({cx},{cy}): {matches}"
        assert matches[0].confidence >= 0.68
    # Cross-key NMS: no two boxes may share the same centre.
    centres = [(d.cx, d.cy) for d in dets]
    assert len(centres) == len(set(centres))


def test_buff_bar_reader_reads_the_initial_buffs(tmp_path):
    cfg, root, frame = demo_frame(tmp_path)
    reader = BuffBarReader(cfg.vision.buff_bar, root)
    observations, available = reader.read(frame)
    assert set(BUFF_STYLE).issubset(available)
    for key in ("red_boost", "precision", "precise_mark", "star_saw", "guiding_star"):
        assert key in observations and observations[key].active is True, key
    assert "flame_heat" not in observations
    assert "bear_morph" not in observations
    # OCR is off in the demo, so stack counts are not read from the x10 labels.
    assert observations["red_boost"].stacks is None
    assert observations["precision"].stacks is None


def test_token_tracker_confirms_tracks_and_splits_old_tracks(tmp_path):
    tracker = TokenTracker(max_age_s=1.0, max_distance_px=70)
    d1 = TokenDetection("red_boost", 0.9, 400, 300, 46, 46)
    out = tracker.update([d1], 0.0)
    assert len(out) == 1 and out[0].track_id == 1
    assert tracker.hits(1) == 1
    assert tracker.is_confirmed(1, min_hits=2) is False

    out = tracker.update([TokenDetection("red_boost", 0.92, 406, 302, 46, 46)], 0.3)
    assert out[0].track_id == 1
    assert tracker.hits(1) == 2
    assert tracker.is_confirmed(1, min_hits=2) is True
    assert 0.25 <= out[0].age_s <= 0.4

    first = tracker.update(
        [TokenDetection("inferno", 0.9, 100, 100, 46, 46), TokenDetection("inferno", 0.9, 500, 100, 46, 46)], 0.5
    )
    assert first[0].track_id != first[1].track_id

    # More than max_age_s without a sighting: the same spot becomes a new track.
    later = tracker.update([TokenDetection("red_boost", 0.9, 406, 302, 46, 46)], 2.0)
    assert later[0].track_id != 1


def test_circle_zone_detector_finds_a_purple_target_ring():
    cfg = Config()
    cfg.vision.target_zones.enabled = True
    detector = CircleZoneDetector(cfg.vision)
    frame = np.full((480, 480, 3), (28, 52, 30), dtype=np.uint8)
    cv2.circle(frame, (240, 240), 56, (255, 0, 255), 9, cv2.LINE_AA)
    cv2.circle(frame, (240, 240), 40, (30, 30, 30), -1, cv2.LINE_AA)
    zones = detector.detect(frame)
    assert zones, "expected the purple ring to produce a zone"
    precise = [z for z in zones if z.kind == "precise"]
    assert precise, f"expected a purple/precise zone, got {zones}"
    best = min(precise, key=lambda z: (z.x - 240) ** 2 + (z.y - 240) ** 2)
    assert abs(best.x - 240) <= 15 and abs(best.y - 240) <= 15
    assert 40 <= best.radius <= 80
