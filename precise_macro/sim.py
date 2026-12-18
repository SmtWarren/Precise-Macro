"""Synthetic closed-loop demo.

The demo draws its own token and buff icons, renders a fake field, and lets the real
runtime read that frame with OpenCV, rank the detected tokens, click them, update the
buff timers and write the uptime logs. No Roblox client or real input is involved.

It is a synchronization drill: the starting state is already close to Scorch
(27/29 boost tokens, 22/24 battle tokens, 2 of 5 field marks), so a short run reaches
the Scorch + X-Flame trigger.
"""

from __future__ import annotations

import copy
import math
import random
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from .catalog import BUFFS, TOKENS
from .config import BuffBarConfig, Config, TargetPlayConfig, TargetZoneConfig
from .engine import MacroRuntime
from .models import Action

FRAME_W = 960
FRAME_H = 540
TOKEN_SIZE = 46
BUFF_SIZE = 38
BUFF_X = 10
BUFF_Y = 10

DEMO_TOKEN_KEYS = [
    "red_boost",
    "target_practice",
    "precise_mark",
    "bear_morph",
    "smiley",
    "pink_petal",
    "red_petal",
    "inferno",
]

# key: (label, main BGR, accent BGR)
TOKEN_STYLE: dict[str, tuple[str, tuple[int, int, int], tuple[int, int, int]]] = {
    "red_boost": ("RB", (40, 40, 210), (100, 160, 255)),
    "target_practice": ("TP", (170, 80, 150), (80, 230, 255)),
    "precise_mark": ("PM", (200, 70, 210), (255, 190, 255)),
    "bear_morph": ("BM", (35, 85, 130), (130, 190, 255)),
    "smiley": ("SM", (30, 190, 245), (60, 60, 60)),
    "pink_petal": ("PK", (140, 105, 255), (230, 210, 255)),
    "red_petal": ("RP", (45, 45, 230), (110, 110, 255)),
    "inferno": ("IN", (20, 110, 240), (80, 220, 255)),
}

BUFF_STYLE: dict[str, tuple[str, tuple[int, int, int], tuple[int, int, int]]] = {
    "red_boost": ("R", (40, 40, 200), (120, 160, 255)),
    "precision": ("P", (220, 150, 30), (80, 220, 255)),
    "precise_mark": ("M", (200, 70, 210), (255, 200, 255)),
    "star_saw": ("SW", (40, 190, 230), (230, 250, 120)),
    "guiding_star": ("GS", (120, 220, 80), (220, 255, 180)),
    "bear_morph": ("B", (35, 85, 130), (130, 190, 255)),
    "pink_petal": ("PK", (140, 105, 255), (240, 220, 255)),
    "red_petal": ("RP", (45, 45, 230), (130, 130, 255)),
    "inspire": ("I", (30, 200, 250), (60, 60, 60)),
    "scorching_star": ("SS", (20, 90, 255), (90, 220, 255)),
    "flame_heat": ("FH", (20, 140, 240), (90, 230, 255)),
}

# Draw order of buff icons in the synthetic buff bar.
BUFF_ORDER = [
    "red_boost",
    "precision",
    "precise_mark",
    "star_saw",
    "guiding_star",
    "bear_morph",
    "pink_petal",
    "red_petal",
    "inspire",
    "scorching_star",
    "flame_heat",
]


def _draw_token_icon(key: str) -> np.ndarray:
    label, color, accent = TOKEN_STYLE[key]
    img = np.zeros((TOKEN_SIZE, TOKEN_SIZE, 4), dtype=np.uint8)
    c = TOKEN_SIZE // 2
    cv2.circle(img, (c, c), 21, (24, 22, 28, 255), -1, cv2.LINE_AA)
    cv2.circle(img, (c, c), 18, color + (255,), -1, cv2.LINE_AA)
    cv2.circle(img, (c, c), 13, accent + (255,), 1, cv2.LINE_AA)
    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = 0.40
    (tw, th), _ = cv2.getTextSize(label, font, scale, 1)
    cv2.putText(img, label, (c - tw // 2, c + th // 2), font, scale, (255, 255, 255, 255), 1, cv2.LINE_AA)
    return img


def _draw_buff_icon(key: str) -> np.ndarray:
    label, color, accent = BUFF_STYLE[key]
    img = np.zeros((BUFF_SIZE, BUFF_SIZE, 4), dtype=np.uint8)
    cv2.rectangle(img, (1, 1), (BUFF_SIZE - 2, BUFF_SIZE - 2), (22, 22, 28, 255), -1)
    cv2.rectangle(img, (1, 1), (BUFF_SIZE - 2, BUFF_SIZE - 2), (170, 170, 185, 255), 1)
    cv2.circle(img, (19, 15), 10, (18, 18, 24, 255), -1, cv2.LINE_AA)
    cv2.circle(img, (19, 15), 9, color + (255,), -1, cv2.LINE_AA)
    cv2.circle(img, (19, 15), 7, accent + (255,), 1, cv2.LINE_AA)
    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = 0.30 if len(label) == 1 else 0.25
    (tw, th), _ = cv2.getTextSize(label, font, scale, 1)
    cv2.putText(img, label, (19 - tw // 2, 15 + th // 2), font, scale, (255, 255, 255, 255), 1, cv2.LINE_AA)
    return img


def ensure_demo_templates(base_dir: str | Path) -> Path:
    """Write synthetic PNG templates into <base_dir>/templates and return that folder."""
    base = Path(base_dir)
    tokens_dir = base / "templates" / "tokens"
    buffs_dir = base / "templates" / "buffs"
    tokens_dir.mkdir(parents=True, exist_ok=True)
    buffs_dir.mkdir(parents=True, exist_ok=True)
    for key in DEMO_TOKEN_KEYS:
        cv2.imwrite(str(tokens_dir / f"{key}.png"), _draw_token_icon(key))
    for key in BUFF_STYLE:
        cv2.imwrite(str(buffs_dir / f"{key}.png"), _draw_buff_icon(key))
    return base / "templates"


def _composite_rgba(dst: np.ndarray, src: np.ndarray, x: int, y: int) -> None:
    if src.ndim != 3 or src.shape[2] != 4:
        return
    sh, sw = src.shape[:2]
    dh, dw = dst.shape[:2]
    x1, y1 = max(0, x), max(0, y)
    x2, y2 = min(dw, x + sw), min(dh, y + sh)
    if x1 >= x2 or y1 >= y2:
        return
    patch = src[y1 - y:y2 - y, x1 - x:x2 - x]
    alpha = patch[:, :, 3:4].astype(np.float32) / 255.0
    rgb = patch[:, :, :3].astype(np.float32)
    region = dst[y1:y2, x1:x2].astype(np.float32)
    dst[y1:y2, x1:x2] = (rgb * alpha + region * (1.0 - alpha)).clip(0, 255).astype(np.uint8)


class SimClock:
    """Fake clock for the demo. Sleeping advances simulated time instantly."""

    def __init__(self, start: float = 1000.0):
        self.t = float(start)

    def __call__(self) -> float:
        return self.t

    def sleep(self, dt: float) -> None:
        self.t += max(0.0, float(dt))

    def advance(self, dt: float) -> None:
        self.t += max(0.0, float(dt))


# Top-left-friendly icon positions for tokens. x, y are token centers in the 960x540 frame.
_INITIAL_TOKENS: list[tuple[str, int, int, float]] = [
    ("pink_petal", 870, 250, 1.0),
    ("precise_mark", 520, 120, 1.0),
    ("precise_mark", 110, 130, 0.94),
    ("red_boost", 430, 290, 1.0),
    ("target_practice", 200, 220, 1.0),
    ("bear_morph", 480, 215, 1.0),
    ("smiley", 180, 400, 1.0),
    ("inferno", 740, 108, 1.0),
    ("red_petal", 90, 445, 1.0),
    ("red_boost", 700, 420, 0.94),
    ("precise_mark", 600, 490, 1.0),
    ("target_practice", 335, 445, 1.0),
    ("precise_mark", 860, 495, 0.94),
    ("red_boost", 770, 180, 1.06),
    ("target_practice", 845, 355, 1.0),
    ("red_boost", 510, 390, 1.0),
]

_SPAWN_WEIGHTS = {
    "red_boost": 24,
    "target_practice": 21,
    "precise_mark": 20,
    "inferno": 10,
    "pink_petal": 6,
    "red_petal": 7,
    "bear_morph": 5,
    "smiley": 4,
}


class SyntheticGame:
    """Small fake BSS world that renders frames and applies picked tokens."""

    def __init__(self, cfg: Config, templates_root: Path, start: float, seed: int = 11):
        self.cfg = cfg
        self.start = float(start)
        self.rng = random.Random(seed)
        self.clock = None  # set by build_demo_runtime
        self.token_icons = {
            key: cv2.imread(str(templates_root / "tokens" / f"{key}.png"), cv2.IMREAD_UNCHANGED)
            for key in DEMO_TOKEN_KEYS
        }
        self.buff_icons = {
            key: cv2.imread(str(templates_root / "buffs" / f"{key}.png"), cv2.IMREAD_UNCHANGED)
            for key in BUFF_STYLE
        }
        self._scaled_cache: dict[tuple[str, int], np.ndarray] = {}
        self._next_id = 1
        self.tokens: list[dict[str, Any]] = []
        self.marks: list[float] = []
        self.buffs: dict[str, tuple[float, int]] = {}
        self.boost_count = 0
        self.battle_count = 0
        self.scorch_active_until = 0.0
        self.scorch_cooldown_until = 0.0
        self.xflame_cooldown_until = 0.0
        self.last_xflame_at: float | None = None
        self.scorch_times: list[float] = []
        self.xflame_times: list[float] = []
        self.scorch_sync_deltas: list[float | None] = []
        self.collected: Counter[str] = Counter()
        self.missed_clicks = 0
        self.clicks = 0
        self.lineup_in_scorch = Counter()
        self.lineup_outside_scorch = Counter()
        self.last_spawn_check = self.start
        self._background = self._build_background()
        self._apply_start_state()
        self._spawn_initial()

    # ------------------------------------------------------------------ setup
    def _apply_start_state(self) -> None:
        data = self.cfg.start_state or {}
        self.boost_count = int(data.get("boost_count", 0))
        self.battle_count = int(data.get("battle_count", 0))
        for key, raw in (data.get("buffs") or {}).items():
            if not raw.get("active", True):
                continue
            rem = float(raw.get("remaining_s", BUFFS[key].duration_s))
            self.buffs[key] = (self.start + rem, int(raw.get("stacks", 1)))
        marks = data.get("field_marks", [])
        if isinstance(marks, (int, float)):
            marks = [self.cfg.boost.precise_mark_duration_s] * int(marks)
        self.marks = [self.start + float(rem) for rem in marks]
        if float(data.get("scorch_active_s", 0) or 0) > 0:
            self.scorch_active_until = self.start + float(data["scorch_active_s"])
            self.buffs["scorching_star"] = (self.scorch_active_until, 1)
        if float(data.get("scorch_cooldown_s", 0) or 0) > 0:
            self.scorch_cooldown_until = self.start + float(data["scorch_cooldown_s"])
        if float(data.get("xflame_cooldown_s", 0) or 0) > 0:
            self.xflame_cooldown_until = self.start + float(data["xflame_cooldown_s"])

    def _build_background(self) -> np.ndarray:
        rng = random.Random(1337)
        y = np.linspace(0, 1, FRAME_H, dtype=np.float32)[:, None]
        x = np.linspace(0, 1, FRAME_W, dtype=np.float32)[None, :]
        bg = np.zeros((FRAME_H, FRAME_W, 3), dtype=np.float32)
        bg[:, :, 0] = 36 + 18 * y + 6 * x
        bg[:, :, 1] = 68 + 35 * y + 12 * x
        bg[:, :, 2] = 38 + 18 * y
        # Scattered flower-like blobs.
        for _ in range(140):
            cx, cy = rng.randint(0, FRAME_W - 1), rng.randint(58, FRAME_H - 1)
            radius = rng.randint(5, 13)
            color = (rng.randint(25, 70), rng.randint(85, 150), rng.randint(35, 85))
            cv2.circle(bg, (cx, cy), radius, color, -1, cv2.LINE_AA)
            cv2.circle(bg, (cx, cy), max(1, radius // 3), (40, 140, 220), -1, cv2.LINE_AA)
        cv2.rectangle(bg, (0, 0), (FRAME_W - 1, 58), (14, 14, 18), -1)
        return bg.clip(0, 255).astype(np.uint8)

    def _spawn_initial(self) -> None:
        for key, x, y, scale in _INITIAL_TOKENS:
            self._add_token(key, x, y, scale, self.start + 40.0)

    def _add_token(self, key: str, x: int, y: int, scale: float, expires_at: float) -> None:
        self.tokens.append(
            {"id": self._next_id, "key": key, "x": int(x), "y": int(y), "scale": float(scale), "expires_at": float(expires_at)}
        )
        self._next_id += 1

    def _spawn_random(self, now: float) -> None:
        keys = list(_SPAWN_WEIGHTS.keys())
        weights = [_SPAWN_WEIGHTS[k] for k in keys]
        key = self.rng.choices(keys, weights=weights, k=1)[0]
        for _ in range(50):
            x = self.rng.randint(72, FRAME_W - 72)
            y = self.rng.randint(104, FRAME_H - 42)
            if all(math.hypot(t["x"] - x, t["y"] - y) >= 64 for t in self.tokens):
                self._add_token(key, x, y, self.rng.choice([0.94, 1.0, 1.06]), now + self.rng.uniform(16.0, 26.0))
                return

    # ------------------------------------------------------------------ simulation
    def _buff_value(self, key: str, now: float) -> tuple[float, int]:
        if key == "precise_mark":
            live = [e for e in self.marks if e > now]
            if not live:
                return 0.0, 0
            return max(live), min(BUFFS["precise_mark"].max_stacks, len(live))
        exp, stacks = self.buffs.get(key, (0.0, 0))
        return (exp, stacks) if exp > now else (0.0, 0)

    def active_buffs(self, now: float) -> list[tuple[str, int]]:
        out: list[tuple[str, int]] = []
        for key in BUFF_ORDER:
            exp, stacks = self._buff_value(key, now)
            if exp > now and stacks > 0:
                out.append((key, stacks))
        return out

    def tick(self, now: float) -> None:
        self.marks = [e for e in self.marks if e > now]
        self.tokens = [t for t in self.tokens if t["expires_at"] > now]
        if now < self.scorch_active_until:
            self.buffs["scorching_star"] = (self.scorch_active_until, 1)
            self.buffs["flame_heat"] = (now + 1.5, 1)
        if now - self.last_spawn_check >= 0.8:
            self.last_spawn_check = now
            if len(self.tokens) < 10:
                self._spawn_random(now)
            if len(self.tokens) < 7:
                self._spawn_random(now)

    def _scorch(self, now: float) -> None:
        delta = None if self.last_xflame_at is None else round(now - self.last_xflame_at, 2)
        self.scorch_times.append(now)
        self.scorch_sync_deltas.append(delta)
        self.scorch_active_until = now + 45.0
        self.scorch_cooldown_until = now + 60.0
        self.boost_count = 0
        self.buffs["scorching_star"] = (now + 45.0, 1)
        self.buffs["flame_heat"] = (now + 1.5, 1)

    def _xflame(self, now: float) -> None:
        self.xflame_times.append(now)
        self.xflame_cooldown_until = now + 20.0
        self.battle_count = 0
        self.last_xflame_at = now

    def _apply_pickup(self, key: str, now: float) -> None:
        spec = TOKENS[key]
        if spec.buff and spec.buff != "precise_mark" and spec.buff in BUFFS:
            bspec = BUFFS[spec.buff]
            old_exp, old_stacks = self.buffs.get(spec.buff, (0.0, 0))
            cur = old_stacks if old_exp > now else 0
            if bspec.max_stacks > 1 and bspec.stack_refresh:
                stacks = min(bspec.max_stacks, cur + spec.buff_stacks) if cur > 0 else min(bspec.max_stacks, spec.buff_stacks)
            else:
                stacks = 1
            self.buffs[spec.buff] = (now + bspec.duration_s, stacks)
        if spec.is_field_mark:
            cap = max(1, self.cfg.boost.field_marks_target)
            self.marks.append(now + self.cfg.boost.precise_mark_duration_s)
            self.marks.sort()
            while len(self.marks) > cap:
                self.marks.pop(0)
        if spec.hold_for_scorch and key in ("smiley", "inspire"):
            if now < self.scorch_active_until:
                self.lineup_in_scorch[key] += 1
            else:
                self.lineup_outside_scorch[key] += 1
        if "boost" in spec.counts:
            if now >= self.scorch_active_until and now >= self.scorch_cooldown_until:
                if self.boost_count >= 29:
                    self._scorch(now)
                else:
                    self.boost_count += 1
        if "battle" in spec.counts:
            if now >= self.xflame_cooldown_until:
                if self.battle_count >= 24:
                    self._xflame(now)
                else:
                    self.battle_count += 1

    def collect_at(self, x: int, y: int, now: float) -> dict[str, Any] | None:
        best = None
        best_dist = 1e9
        for tok in self.tokens:
            if tok["expires_at"] <= now:
                continue
            dist = math.hypot(tok["x"] - x, tok["y"] - y)
            if dist <= 18.0 and dist < best_dist:
                best = tok
                best_dist = dist
        if best is None:
            self.missed_clicks += 1
            return None
        self.tokens.remove(best)
        self.collected[best["key"]] += 1
        self._apply_pickup(best["key"], now)
        return best

    # ------------------------------------------------------------------ rendering
    def grab(self) -> np.ndarray:
        assert self.clock is not None
        now = self.clock()
        self.tick(now)
        frame = self._background.copy()

        for slot, (key, stacks) in enumerate(self.active_buffs(now)):
            icon = self.buff_icons[key]
            x = BUFF_X + slot * BUFF_SIZE
            y = BUFF_Y
            _composite_rgba(frame, icon, x, y)
            if stacks > 1:
                text = f"x{stacks}"
                cv2.putText(frame, text, (x + 9, y + 36), cv2.FONT_HERSHEY_SIMPLEX, 0.28, (10, 10, 10), 2, cv2.LINE_AA)
                cv2.putText(frame, text, (x + 9, y + 36), cv2.FONT_HERSHEY_SIMPLEX, 0.28, (255, 255, 255), 1, cv2.LINE_AA)

        for tok in self.tokens:
            key = tok["key"]
            icon = self.token_icons[key]
            width = int(round(TOKEN_SIZE * tok["scale"]))
            cache_key = (key, width)
            scaled = self._scaled_cache.get(cache_key)
            if scaled is None:
                interp = cv2.INTER_AREA if width < TOKEN_SIZE else cv2.INTER_LINEAR
                scaled = cv2.resize(icon, (width, width), interpolation=interp)
                self._scaled_cache[cache_key] = scaled
            _composite_rgba(frame, scaled, int(round(tok["x"] - width / 2)), int(round(tok["y"] - width / 2)))
        return frame

    def close(self) -> None:
        return None

    def extra_summary(self) -> dict[str, Any]:
        def rel(values: list[float]) -> list[float]:
            return [round(v - self.start, 2) for v in values]

        synced = sum(1 for d in self.scorch_sync_deltas if d is not None and 0.0 <= d <= self.cfg.boost.xflame_sync_window_s)
        return {
            "synthetic": True,
            "scorch_starts_s": rel(self.scorch_times),
            "xflames_s": rel(self.xflame_times),
            "scorch_xflame_delta_s": self.scorch_sync_deltas,
            "synced_scorches": synced,
            "tokens_collected_game": dict(self.collected),
            "sim_missed_clicks": self.missed_clicks,
            "lineup_in_scorch": dict(self.lineup_in_scorch),
            "lineup_outside_scorch": dict(self.lineup_outside_scorch),
        }


class SyntheticController:
    """Input backend that applies clicks to the synthetic game instead of the desktop."""

    backend = "synthetic"

    def __init__(self, game: SyntheticGame, clock: SimClock):
        self.game = game
        self.clock = clock
        self.clicks = 0
        self.hotkeys = 0

    def execute(self, action: Action) -> None:
        now = self.clock()
        if action.kind == "click" and action.x is not None and action.y is not None:
            self.clicks += 1
            self.game.clicks += 1
            self.game.collect_at(int(action.x), int(action.y), now)
        elif action.kind == "key":
            self.hotkeys += 1

    def click(self, x: int, y: int, hold_s: float = 0.02) -> None:
        self.clicks += 1
        self.game.collect_at(int(x), int(y), self.clock())

    def press(self, key: str, hold_s: float = 0.04) -> None:
        self.hotkeys += 1

    def close(self) -> None:
        return None

    def extra_summary(self) -> dict[str, Any]:
        out = self.game.extra_summary()
        out.update({"sim_clicks": self.clicks, "sim_hotkeys": self.hotkeys})
        return out


def make_demo_config(base_cfg: Config, log_dir: str, seconds: float) -> Config:
    """Return a copy of base_cfg configured for the synthetic demo."""
    dcfg = copy.deepcopy(base_cfg)
    dcfg.dry_run = True
    dcfg.session_name = "demo_red_boost"
    dcfg.target_duration_minutes = max(0.05, float(seconds) / 60.0)
    dcfg.loop_hz = 3.5
    dcfg.log_interval_s = 1.0
    dcfg.log_dir = str(Path(log_dir).resolve())
    dcfg.capture.source = "demo"
    dcfg.capture.region = None
    dcfg.vision.backend = "template"
    dcfg.vision.templates_dir = "templates"
    dcfg.vision.token_roi = [0.03, 0.13, 0.97, 0.96]
    dcfg.vision.scales = [0.94, 1.0, 1.06]
    dcfg.vision.downscale = 0.5
    dcfg.vision.token_threshold = 0.68
    dcfg.vision.nms_iou = 0.3
    dcfg.vision.min_hits = 1
    dcfg.vision.track_max_age_s = 1.0
    dcfg.vision.track_max_distance_px = 70
    dcfg.vision.buff_bar = BuffBarConfig(
        enabled=True,
        x=BUFF_X,
        y=BUFF_Y,
        icon_size=BUFF_SIZE,
        max_icons=12,
        threshold=0.64,
        search_px=2,
        ocr=False,
    )
    dcfg.vision.target_zones = TargetZoneConfig(enabled=False)
    dcfg.vision.target_play = TargetPlayConfig(enabled=False)
    dcfg.vision.yolo_model = "models/tokens.pt"
    dcfg.schedules = []
    dcfg.input.backend = "dry_run"
    dcfg.input.click_cooldown_s = 0.35
    dcfg.input.same_token_cooldown_s = 1.0

    # Make the scheduling rules explicit so the demo does not depend on a custom file.
    dcfg.boost.field_marks_target = 5
    dcfg.boost.field_marks_min_before_scorch = 4
    dcfg.boost.precise_mark_duration_s = 22.0
    dcfg.boost.precision_target = 10
    dcfg.boost.red_boost_target = 10
    dcfg.boost.max_sync_delay_s = 14.0
    dcfg.boost.xflame_sync_window_s = 2.5
    dcfg.boost.xflame_late_after_s = 2.5
    dcfg.boost.xflame_late_rescue_s = 8.0
    dcfg.boost.sync_xflame = True
    dcfg.boost.xflame_hold_boost_margin = 5
    dcfg.boost.hold_buffs_until_scorch = True
    dcfg.boost.smiley_requires_pink_petal = True
    dcfg.boost.zone_override_margin = 9999.0
    dcfg.boost.minimum_pick_utility = -25.0
    dcfg.boost.disabled_tokens = []
    dcfg.boost.token_priorities = {}
    dcfg.boost.token_min_confidence = {}

    dcfg.start_state = {
        "boost_count": 27,
        "battle_count": 22,
        "field_marks": [18.0, 15.0],
        "buffs": {
            "red_boost": {"active": True, "stacks": 10, "remaining_s": 12.0},
            "precision": {"active": True, "stacks": 10, "remaining_s": 65.0},
            "star_saw": {"active": True, "stacks": 1, "remaining_s": 30.0},
            "guiding_star": {"active": True, "stacks": 1, "remaining_s": 600.0},
        },
    }
    dcfg.validate()
    return dcfg


def build_demo_runtime(
    base_cfg: Config,
    *,
    log_dir: str = "logs",
    seconds: float = 45.0,
    seed: int = 11,
    workdir: str | None = None,
) -> tuple[MacroRuntime, SyntheticGame, SyntheticController]:
    """Create (runtime, game, controller) for the synthetic closed-loop demo."""
    root = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix="precise_macro_demo_"))
    root.mkdir(parents=True, exist_ok=True)
    templates_root = ensure_demo_templates(root)
    dcfg = make_demo_config(base_cfg, log_dir, seconds)
    clock = SimClock(1000.0)
    game = SyntheticGame(dcfg, templates_root, clock(), seed=seed)
    game.clock = clock
    controller = SyntheticController(game, clock)
    runtime = MacroRuntime(
        dcfg,
        base_dir=root,
        frame_source=game,
        controller=controller,
        clock=clock,
        sleep=clock.sleep,
        demo_meta={"synthetic": True, "seed": seed, "seconds": seconds, "workdir": str(root)},
    )
    return runtime, game, controller
