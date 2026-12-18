"""YAML configuration with safe defaults and validation."""

from __future__ import annotations

from dataclasses import dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Any, get_type_hints

import yaml

from .catalog import BUFFS, TOKENS


@dataclass
class CaptureConfig:
    monitor: int = 1
    # x, y, w, h in screen pixels. None means the whole monitor.
    region: list[int] | None = None
    # screen: live desktop capture. image: a single image file (for offline tests).
    source: str = "screen"
    image_path: str | None = None
    # Simulation speed for "demo" mode. 0 means run as fast as possible.
    demo_step_s: float = 0.35


@dataclass
class TargetZoneConfig:
    # Hough-circle target zones. Off by default: enable only after testing on your UI.
    # The base HSV range should match the purple/farthest target. Add green/yellow
    # target ranges to extra_hsv_ranges if you want target play to activate all three.
    enabled: bool = False
    hsv_lower: list[int] = field(default_factory=lambda: [135, 110, 120])
    hsv_upper: list[int] = field(default_factory=lambda: [170, 255, 255])
    # Each entry is [hsv_lower, hsv_upper] for another target-ring color.
    extra_hsv_ranges: list[list[list[int]]] = field(default_factory=list)
    # Used to label a detected circle as the purple/farthest (Precise Mark) target.
    purple_hsv_lower: list[int] = field(default_factory=lambda: [135, 110, 120])
    purple_hsv_upper: list[int] = field(default_factory=lambda: [170, 255, 255])
    purple_ring_fraction: float = 0.3
    min_radius: int = 30
    max_radius: int = 120
    min_dist: int = 60
    param1: int = 100
    param2: int = 30
    margin_px: int = 12
    max_zones: int = 12


@dataclass
class TargetPlayConfig:
    """Optional automatic Target Practice resolution. Requires target_zones.enabled."""
    enabled: bool = False
    # auto: purple-only when field marks are missing, otherwise all 3 for Precision.
    mode: str = "auto"  # auto | all | purple_only
    activate_outside_scorch_only: bool = True
    travel_timeout_s: float = 2.5
    phase_timeout_s: float = 7.0
    target_wait_s: float = 2.0
    use_for_precision: bool = True
    use_for_precise_marks: bool = True


@dataclass
class BuffBarConfig:
    enabled: bool = True
    # Top-left of the first icon, in screen pixels. 38x38 at y=36 matches Natro's layout.
    x: int = 0
    y: int = 36
    icon_size: int = 38
    max_icons: int = 20
    threshold: float = 0.66
    search_px: int = 2
    # Crop each icon before matching. Ignored area: top/bottom text and background fill.
    inset: list[float] = field(default_factory=lambda: [0.14, 0.06, 0.86, 0.68])
    # Optional OCR for stack counts. Needs pytesseract and the Tesseract binary.
    ocr: bool = False
    # Values larger than this are treated as a bad OCR read.
    max_stack_hint: dict[str, int] = field(default_factory=dict)


@dataclass
class VisionConfig:
    backend: str = "template"  # template | yolo
    templates_dir: str = "templates"
    token_roi: list[float] = field(default_factory=lambda: [0.03, 0.12, 0.97, 0.94])
    scales: list[float] = field(default_factory=lambda: [0.86, 0.93, 1.0, 1.07, 1.15])
    # Match on a downscaled copy of the token ROI, then map boxes back to screen pixels.
    # 0.5 is about 4x faster; use 1.0 if small tokens are missed.
    downscale: float = 1.0
    token_threshold: float = 0.7
    nms_iou: float = 0.3
    max_detections: int = 30
    max_templates: int = 48
    alpha_threshold: int = 32
    # If true, tokens must be seen for min_hits frames before the planner can pick them.
    min_hits: int = 1
    # How long a track survives without a detection.
    track_max_age_s: float = 1.2
    # Maximum distance in pixels to match a detection to an existing track.
    track_max_distance_px: int = 70
    yolo_model: str = "models/tokens.pt"
    yolo_confidence: float = 0.45
    target_zones: TargetZoneConfig = field(default_factory=TargetZoneConfig)
    target_play: TargetPlayConfig = field(default_factory=TargetPlayConfig)
    buff_bar: BuffBarConfig = field(default_factory=BuffBarConfig)


@dataclass
class InputConfig:
    backend: str = "pydirectinput"  # pydirectinput | dry_run (dry_run is forced by top-level dry_run)
    click_cooldown_s: float = 0.35
    same_token_cooldown_s: float = 1.2
    click_hold_s: float = 0.02
    key_hold_s: float = 0.04
    press_gap_s: float = 0.12
    hotkey_start: str = "f8"
    hotkey_pause: str = "f9"
    hotkey_stop: str = "f10"
    hotkey_toggle_dry_run: str = "f7"


@dataclass
class BoostConfig:
    field_marks_target: int = 5
    field_marks_min_before_scorch: int = 4
    precise_mark_duration_s: float = 22.0
    precision_target: int = 10
    red_boost_target: int = 10
    # If Scorch is ready but X-Flame is not, wait this long for marks/buffs. After this,
    # the planner can trigger Scorch without reaching the preferred mark count.
    max_sync_delay_s: float = 14.0
    # X-Flame may start this many seconds before Scorch or after it and still count as synced.
    xflame_sync_window_s: float = 2.5
    # If Scorch starts and X-Flame has not started after this many seconds, treat it as late.
    xflame_late_after_s: float = 2.5
    # If X-Flame starts within this many seconds after Scorch, accept it as a late pair
    # instead of waiting for the next X-Flame.
    xflame_late_rescue_s: float = 8.0
    hold_buffs_until_scorch: bool = True
    smiley_requires_pink_petal: bool = True
    # Let one target stay untriggered to refresh red boost? The planner only models the
    # preference as a small penalty when red boost stacks are already at target.
    keep_targets_for_refresh: bool = True
    # Time window after Scorch starts in which a "scorch_start" schedule item may fire.
    scorch_start_window_s: float = 3.0
    # True: hold boost/battle tokens until X-Flame and Scorch can start together.
    # Set false if you do not use a Demon Mask or want Scorch on every 30th boost.
    sync_xflame: bool = True
    # When X-Flame is one token away, hold battle tokens once boost_count is within
    # this many tokens of 29 (for example 29 - 5 = 24).
    xflame_hold_boost_margin: int = 5
    # Do not enter a target zone during Scorch. A token must beat the best safe token
    # by this many utility points to override the rule. Keep this high by default.
    zone_override_margin: float = 9999.0
    target_zone_margin_px: int = 8
    distance_penalty: float = 8.0
    minimum_pick_utility: float = -25.0
    disabled_tokens: list[str] = field(default_factory=list)
    # Base priority overrides, applied on top of the catalog.
    token_priorities: dict[str, float] = field(default_factory=dict)
    token_min_confidence: dict[str, float] = field(default_factory=dict)


@dataclass
class ScheduleItem:
    name: str
    key: str | None = None
    when: str = "at"  # at | scorch_start | sync_lineup | star_saw_missing
    at_s: float = 0.0
    repeat: int = 1
    repeat_gap_s: float = 0.0
    cooldown_s: float = 0.0
    enabled: bool = True
    presses: int = 1
    press_gap_s: float = 0.0
    requires_pink_petal: bool = False
    min_elapsed_s: float = 0.0
    max_per_boost: int = 0
    # Optional buff to start/refresh in the tracker when this hotbar item is used.
    buff: str | None = None


def default_schedules() -> list[ScheduleItem]:
    """Refresh timings from the red boost guide. Bind keys in config.yaml to enable them."""
    return [
        ScheduleItem(name="glitter_1", when="at", at_s=0, cooldown_s=30, buff="field_boost"),
        ScheduleItem(name="super_smoothie_1", when="at", at_s=0, cooldown_s=30, buff="super_smoothie"),
        ScheduleItem(name="loaded_dice", when="at", at_s=1, repeat=2, repeat_gap_s=1.5, cooldown_s=30, buff="field_boost"),
        ScheduleItem(name="glitter_2", when="at", at_s=885, cooldown_s=30, buff="field_boost"),
        ScheduleItem(name="field_dice", when="at", at_s=887, cooldown_s=30, buff="field_boost"),
        ScheduleItem(name="super_smoothie_2", when="at", at_s=1200, cooldown_s=30, buff="super_smoothie"),
        ScheduleItem(name="star_saw", when="star_saw_missing", cooldown_s=31, presses=3, press_gap_s=0.1, min_elapsed_s=5, buff="star_saw"),
        ScheduleItem(name="jelly_beans", when="scorch_start", cooldown_s=180, max_per_boost=1),
        ScheduleItem(name="festive_beans", when="sync_lineup", cooldown_s=7200, requires_pink_petal=True, max_per_boost=1, buff="festive_blessing"),
    ]


@dataclass
class Config:
    dry_run: bool = True
    target_duration_minutes: float = 40.0
    loop_hz: float = 8.0
    log_interval_s: float = 1.0
    log_dir: str = "logs"
    session_name: str = "red_boost"
    capture: CaptureConfig = field(default_factory=CaptureConfig)
    vision: VisionConfig = field(default_factory=VisionConfig)
    input: InputConfig = field(default_factory=InputConfig)
    boost: BoostConfig = field(default_factory=BoostConfig)
    schedules: list[ScheduleItem] = field(default_factory=default_schedules)
    # Initial counters for "demo" and for resuming mid-cycle in "run".
    start_state: dict[str, Any] = field(default_factory=dict)

    def validate(self) -> None:
        if self.loop_hz <= 0 or self.loop_hz > 60:
            raise ValueError("loop_hz must be between 0 and 60")
        if self.target_duration_minutes <= 0:
            raise ValueError("target_duration_minutes must be positive")
        if self.boost.field_marks_target < 1:
            raise ValueError("boost.field_marks_target must be at least 1")
        if self.boost.field_marks_min_before_scorch > self.boost.field_marks_target:
            raise ValueError("field_marks_min_before_scorch cannot exceed field_marks_target")
        if self.boost.xflame_sync_window_s < 0 or self.boost.max_sync_delay_s < 0:
            raise ValueError("sync windows must be non-negative")
        if self.vision.backend not in ("template", "yolo"):
            raise ValueError("vision.backend must be 'template' or 'yolo'")
        if not (0.25 <= self.vision.downscale <= 1.0):
            raise ValueError("vision.downscale must be between 0.25 and 1.0")
        if not self.vision.scales or any(s <= 0 for s in self.vision.scales):
            raise ValueError("vision.scales must contain positive numbers")
        if self.vision.target_play.mode not in ("auto", "all", "purple_only"):
            raise ValueError("vision.target_play.mode must be 'auto', 'all' or 'purple_only'")
        if self.vision.target_play.enabled and not self.vision.target_zones.enabled:
            raise ValueError("vision.target_play.enabled requires vision.target_zones.enabled")
        for rng in self.vision.target_zones.extra_hsv_ranges:
            if len(rng) != 2 or len(rng[0]) != 3 or len(rng[1]) != 3:
                raise ValueError("Each extra_hsv_ranges entry must be [[h,s,v], [h,s,v]]")
        if self.capture.source not in ("screen", "image", "demo"):
            raise ValueError("capture.source must be 'screen', 'image' or 'demo'")
        if len(self.vision.token_roi) != 4:
            raise ValueError("vision.token_roi must be [x1, y1, x2, y2] as fractions")
        if not (0 <= self.vision.token_roi[0] < self.vision.token_roi[2] <= 1):
            raise ValueError("vision.token_roi x values must increase inside 0..1")
        if not (0 <= self.vision.token_roi[1] < self.vision.token_roi[3] <= 1):
            raise ValueError("vision.token_roi y values must increase inside 0..1")
        for key in self.boost.disabled_tokens:
            if key not in TOKENS:
                raise ValueError(f"Unknown token in disabled_tokens: {key}")
        for key in list(self.boost.token_priorities) + list(self.boost.token_min_confidence):
            if key not in TOKENS:
                raise ValueError(f"Unknown token override: {key}")
        valid_when = {"at", "scorch_start", "sync_lineup", "star_saw_missing"}
        for item in self.schedules:
            if item.when not in valid_when:
                raise ValueError(f"Schedule item {item.name!r} has invalid when={item.when!r}")
            if item.presses < 1 or item.repeat < 1:
                raise ValueError(f"Schedule item {item.name!r} needs repeat and presses >= 1")
            if item.buff is not None and item.buff not in BUFFS:
                raise ValueError(f"Schedule item {item.name!r} has unknown buff {item.buff!r}")
        for key, value in self.start_state.get("buffs", {}).items():
            if key not in BUFFS:
                raise ValueError(f"start_state.buffs has unknown buff {key!r}")
        for key, value in self.vision.buff_bar.max_stack_hint.items():
            if key not in BUFFS:
                raise ValueError(f"Unknown buff in buff_bar.max_stack_hint: {key}")


def _build(cls: type, data: Any) -> Any:
    """Build nested config dataclasses from plain dictionaries, ignoring unknown keys."""
    if not is_dataclass(cls):
        return data
    data = data or {}
    if not isinstance(data, dict):
        raise ValueError(f"{cls.__name__} must be a mapping")
    hints = get_type_hints(cls)
    kwargs: dict[str, Any] = {}
    for f in fields(cls):
        if f.name not in data:
            continue
        value = data[f.name]
        hint = hints.get(f.name)
        origin = getattr(hint, "__origin__", None)
        if isinstance(value, dict) and is_dataclass(hint):
            kwargs[f.name] = _build(hint, value)
        elif f.name == "schedules":
            kwargs[f.name] = [ScheduleItem(**{k: v for k, v in item.items() if k in ScheduleItem.__dataclass_fields__}) for item in value]
        else:
            kwargs[f.name] = value
    return cls(**kwargs)


def load_config(path: str | Path) -> Config:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError("Config root must be a mapping")
    cfg = _build(Config, data)
    cfg.validate()
    return cfg


def config_to_dict(cfg: Config) -> dict[str, Any]:
    """Plain-data form, useful for logs and tests."""
    if is_dataclass(cfg):
        return {f.name: config_to_dict(getattr(cfg, f.name)) for f in fields(cfg)}
    if isinstance(cfg, list):
        return [config_to_dict(v) for v in cfg]
    if isinstance(cfg, Path):
        return str(cfg)
    return cfg
