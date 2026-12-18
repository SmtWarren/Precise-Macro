"""Shared data models for Precise-Macro."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Phase(str, Enum):
    IDLE = "idle"
    BUILD = "build"
    SYNC = "sync"
    SCORCH = "scorch"
    COOLDOWN = "cooldown"
    PAUSED = "paused"
    STOPPED = "stopped"


@dataclass(frozen=True)
class TokenSpec:
    """Everything the planner needs to know about one kind of token."""

    key: str
    label: str
    category: str
    base_priority: float
    min_confidence: float = 0.62
    buff: str | None = None
    buff_stacks: int = 1
    counts: tuple[str, ...] = ()
    hold_for_scorch: bool = False
    needs_pink_petal: bool = False
    ignore_target_zones: bool = False
    is_field_mark: bool = False
    # Typical lifetime of the on-field token. Used for expiry urgency only.
    token_life_s: float = 8.0


@dataclass(frozen=True)
class BuffSpec:
    key: str
    label: str
    duration_s: float
    max_stacks: int = 1
    target_uptime: float = 0.0
    refresh_margin_s: float = 2.5
    stack_refresh: bool = True
    # True when the buff cannot be extended by simply collecting another token.
    depends_on_position: bool = False


@dataclass
class TokenDetection:
    key: str
    confidence: float
    x: int
    y: int
    w: int
    h: int
    track_id: int | None = None
    age_s: float = 0.0

    @property
    def cx(self) -> int:
        return self.x + self.w // 2

    @property
    def cy(self) -> int:
        return self.y + self.h // 2

    @property
    def center(self) -> tuple[int, int]:
        return self.cx, self.cy

    @property
    def area(self) -> int:
        return self.w * self.h

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "confidence": round(self.confidence, 3),
            "x": self.x,
            "y": self.y,
            "w": self.w,
            "h": self.h,
            "cx": self.cx,
            "cy": self.cy,
            "track_id": self.track_id,
            "age_s": round(self.age_s, 2),
        }


@dataclass
class ScoredToken:
    detection: TokenDetection
    spec: TokenSpec
    utility: float
    reason: str
    hold: bool = False
    best_track_id: int | None = None
    track_utility: float = 0.0


@dataclass
class BuffObservation:
    key: str
    active: bool
    stacks: int | None = None
    remaining_s: float | None = None
    fill: float | None = None
    confidence: float = 1.0


@dataclass
class BuffState:
    active: bool = False
    remaining_s: float | None = 0.0
    stacks: int = 0
    source: str = "inferred"
    observed: bool = False
    last_change: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        return {
            "active": self.active,
            "remaining_s": None if self.remaining_s is None else round(self.remaining_s, 2),
            "stacks": self.stacks,
            "source": self.source,
            "observed": self.observed,
        }


@dataclass(frozen=True)
class Zone:
    """A target-like circle on the field that should be avoided during Scorch."""

    x: int
    y: int
    radius: int
    confidence: float = 1.0
    kind: str = "target"  # "precise" for a purple/farthest target, else "target"

    def contains(self, px: int, py: int, margin_px: int = 0) -> bool:
        dx, dy = px - self.x, py - self.y
        return dx * dx + dy * dy <= (self.radius + margin_px) ** 2


@dataclass
class WorldState:
    time: float
    elapsed: float
    phase: Phase
    buffs: dict[str, BuffState]
    boost_count: int = 0
    battle_count: int = 0
    xflame_cooldown_s: float = 0.0
    xflame_since_s: float | None = None
    scorch_cooldown_s: float = 0.0
    scorch_elapsed_s: float | None = None
    field_marks: tuple[float, ...] = ()
    sync_elapsed_s: float = 0.0
    zones: tuple[Zone, ...] = ()
    bag_fill: float | None = None
    xflame_started_this_cycle: bool = False
    xflame_synced_with_scorch: bool = False

    @property
    def scorch_ready(self) -> bool:
        return self.boost_count >= 29 and self.scorch_cooldown_s <= 0.0

    @property
    def xflame_ready(self) -> bool:
        return self.battle_count >= 24 and self.xflame_cooldown_s <= 0.0

    def buff(self, key: str) -> BuffState:
        return self.buffs.get(key, BuffState())

    def buff_active(self, key: str) -> bool:
        return self.buff(key).active

    def buff_stacks(self, key: str) -> int:
        return self.buff(key).stacks

    def buff_remaining(self, key: str, default_if_unknown: float = 5.0) -> float:
        state = self.buff(key)
        if not state.active:
            return 0.0
        if state.remaining_s is None:
            return default_if_unknown
        return max(0.0, state.remaining_s)


@dataclass
class Action:
    kind: str  # click | key | wait | note
    reason: str = ""
    key: str | None = None
    x: int | None = None
    y: int | None = None
    token_key: str | None = None
    track_id: int | None = None
    score: float = 0.0
    presses: int = 1
    press_gap_s: float = 0.0
    name: str = ""
    meta: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "reason": self.reason,
            "key": self.key,
            "x": self.x,
            "y": self.y,
            "token_key": self.token_key,
            "track_id": self.track_id,
            "score": round(self.score, 2),
            "presses": self.presses,
            "press_gap_s": self.press_gap_s,
            "name": self.name,
            "meta": self.meta,
        }
