"""Red-boost state machine: buff timers, Scorch/X-Flame sync and counters."""

from __future__ import annotations

from dataclasses import replace

from .catalog import BUFFS, FIELD_MARK_BUFF, TOKENS
from .config import Config
from .models import (
    BuffObservation,
    BuffState,
    Phase,
    TokenSpec,
    WorldState,
    Zone,
)


class RedBoostState:
    """Tracks one boost session.

    Two sources of truth are merged:
      * buff bar observations (when a template for that buff exists), and
      * timer/event inference from picked tokens, hotbar presses and start_state.

    Scorch activates on the next boost token after count 29, with a 60 s cooldown.
    X-Flame activates on the next battle token after count 24, with a 20 s cooldown.
    This mirrors the guide: 30 boost tokens for Scorch, 25 battle tokens for X-Flame.
    """

    def __init__(self, cfg: Config, now: float):
        self.cfg = cfg
        self.boost_cfg = cfg.boost
        self.now = now
        self.last_tick = now
        self.started = False
        self.paused = False
        self.start_time = now
        self.events: list[dict] = []

        self.buffs: dict[str, BuffState] = {key: BuffState() for key in BUFFS}
        self.field_mark_expiries: list[float] = []
        self.boost_count = 0
        self.battle_count = 0
        self.scorch_active_until = 0.0
        self.scorch_cooldown_until = 0.0
        self.scorch_started_at: float | None = None
        self.scorch_cycle_id = 0
        self.xflame_cooldown_until = 0.0
        self.xflame_active_until = 0.0
        self.last_xflame_at: float | None = None
        self.sync_started_at: float | None = None
        self.sync_xflame_at: float | None = None
        self.xflame_synced_with_scorch = False
        self.available_buff_keys: set[str] = set()
        self._sync_warned = False
        self._apply_start_state(now)

    # ------------------------------------------------------------------ setup
    def _apply_start_state(self, now: float) -> None:
        data = self.cfg.start_state or {}
        self.boost_count = max(0, min(29, int(data.get("boost_count", 0))))
        self.battle_count = max(0, min(24, int(data.get("battle_count", 0))))
        if float(data.get("xflame_cooldown_s", 0) or 0) > 0:
            self.xflame_cooldown_until = now + float(data["xflame_cooldown_s"])
        if float(data.get("scorch_cooldown_s", 0) or 0) > 0:
            self.scorch_cooldown_until = now + float(data["scorch_cooldown_s"])
        if float(data.get("scorch_active_s", 0) or 0) > 0:
            self._start_scorch_from_vision(now, duration_s=float(data["scorch_active_s"]))
        for key, raw in (data.get("buffs") or {}).items():
            spec = BUFFS[key]
            if isinstance(raw, (int, float)):
                raw = {"active": True, "stacks": int(raw), "remaining_s": spec.duration_s}
            if not raw.get("active", True):
                continue
            rem = raw.get("remaining_s", spec.duration_s)
            self.buffs[key] = BuffState(
                active=True,
                remaining_s=None if rem is None else float(rem),
                stacks=int(raw.get("stacks", 1)),
                source="start_state",
                observed=False,
                last_change=now,
            )
        marks = data.get("field_marks")
        if marks is not None:
            if isinstance(marks, (int, float)):
                marks = [self.boost_cfg.precise_mark_duration_s] * int(marks)
            self.field_mark_expiries = [now + float(rem) for rem in marks]
        if self.boost_count >= 29 and not self._scorch_active(now):
            self.sync_started_at = now
        if self.buffs[FIELD_MARK_BUFF].source == "start_state":
            # Let the event model own the precise-mark buff until vision confirms it.
            pass

    def start(self, now: float) -> None:
        self.started = True
        self.paused = False
        self.start_time = now
        self.last_tick = now
        self._emit("session_state", now, state="started")

    def pause(self, now: float) -> None:
        self.tick(now)
        self.paused = True
        self._emit("session_state", now, state="paused")

    def resume(self, now: float) -> None:
        self.last_tick = now
        self.paused = False
        self._emit("session_state", now, state="resumed")

    def stop(self, now: float) -> None:
        self.tick(now)
        self.started = False
        self.paused = False
        self._emit("session_state", now, state="stopped")

    # ------------------------------------------------------------------ helpers
    def _emit(self, kind: str, now: float, **data) -> None:
        item = {"kind": kind, "time": now}
        item.update(data)
        self.events.append(item)

    def drain_events(self) -> list[dict]:
        out, self.events = self.events, []
        return out

    def _scorch_active(self, now: float) -> bool:
        return now < self.scorch_active_until

    def _sync_window(self) -> float:
        return self.boost_cfg.xflame_sync_window_s

    def _sync_x_valid(self, now: float) -> bool:
        return (
            self.sync_xflame_at is not None
            and 0.0 <= now - self.sync_xflame_at <= self._sync_window()
        )

    def _xflame_visual_active(self, now: float) -> bool:
        return now < self.xflame_active_until

    # ------------------------------------------------------------------ time
    def tick(self, now: float) -> None:
        if now < self.last_tick:
            self.last_tick = now
            return
        dt = now - self.last_tick
        self.last_tick = now
        self.now = now
        if self.paused:
            return

        # Buff timers.
        for key, b in self.buffs.items():
            if not b.active:
                continue
            if b.remaining_s is not None:
                b.remaining_s -= dt
                if b.remaining_s <= 0.0 and not b.observed:
                    b.active = False
                    b.remaining_s = 0.0
                    b.stacks = 0
                    b.last_change = now
                elif b.remaining_s < 0.0:
                    # Seen by vision, timer ran out: hold it briefly until the next frame.
                    b.remaining_s = 0.0

        # Field marks.
        if self.field_mark_expiries:
            self.field_mark_expiries = [exp for exp in self.field_mark_expiries if exp > now]
            if not self.field_mark_expiries and FIELD_MARK_BUFF not in self.available_buff_keys:
                b = self.buffs[FIELD_MARK_BUFF]
                if b.active and b.source != "start_state":
                    b.active = False
                    b.remaining_s = 0.0
                    b.stacks = 0
                    b.source = "field_marks"
                    b.last_change = now

        # Scorch end.
        if self.scorch_active_until and now >= self.scorch_active_until:
            self._end_scorch(now, reason="timer")
        elif self.scorch_active_until == 0.0 and self.buffs["scorching_star"].active and self.buffs["scorching_star"].source not in ("pickup", "start_state"):
            # Buff bar says Scorch is gone.
            b = self.buffs["scorching_star"]
            if b.observed:
                self._end_scorch(now, reason="vision")

        # X-Flame pairing window expired before Scorch was triggered.
        if (
            self.sync_started_at is not None
            and not self._scorch_active(now)
            and self.sync_xflame_at is not None
            and not self._sync_x_valid(now)
        ):
            age = now - self.sync_xflame_at
            self.sync_xflame_at = None
            self._emit("xflame_resync", now, early_by_s=round(age, 2))
            self._sync_warned = False

    def _end_scorch(self, now: float, reason: str) -> None:
        was_active = self.scorch_started_at is not None and self.scorch_active_until > 0.0
        self.scorch_active_until = 0.0
        self.scorch_started_at = None
        self.xflame_synced_with_scorch = False
        self.sync_started_at = None
        self.sync_xflame_at = None
        b = self.buffs["scorching_star"]
        b.active = False
        b.remaining_s = 0.0
        b.stacks = 0
        b.observed = False
        b.source = "timer"
        b.last_change = now
        if was_active:
            self._emit("scorch_end", now, reason=reason)

    # ------------------------------------------------------------------ vision
    def update_observations(
        self,
        observations: dict[str, BuffObservation],
        available_keys: set[str] | list[str] | tuple[str, ...],
        now: float,
    ) -> None:
        self.available_buff_keys = set(available_keys)
        for key in self.available_buff_keys:
            if key not in BUFFS:
                continue
            obs = observations.get(key) or BuffObservation(key, False)
            b = self.buffs[key]
            b_spec = BUFFS[key]

            if key == "scorching_star":
                if obs.active:
                    if not self._scorch_active(now) and not b.active:
                        self._start_scorch_from_vision(now)
                    b.active = True
                    b.observed = True
                    b.source = "vision"
                    b.stacks = 1
                    if b.remaining_s is None or b.remaining_s <= 0.0:
                        # Timer expired but the icon is still visible: extend one frame at a time.
                        b.remaining_s = 0.75
                    continue
                if b.observed:
                    # The buff bar is authoritative once it has confirmed Scorch.
                    if self._scorch_active(now):
                        self._end_scorch(now, reason="vision")
                    else:
                        b.active = False
                        b.remaining_s = 0.0
                        b.stacks = 0
                        b.observed = False
                        b.source = "vision"
                continue

            if obs.active:
                stacks = obs.stacks if obs.stacks is not None else max(1, b.stacks)
                if key == FIELD_MARK_BUFF and obs.stacks is None:
                    # OCR is optional. Without it, infer Precise Mark stacks from the
                    # number of live field marks instead of leaving the old value stale.
                    live_marks = sum(1 for exp in self.field_mark_expiries if exp > now)
                    if live_marks > 0:
                        stacks = min(BUFFS[FIELD_MARK_BUFF].max_stacks, live_marks)
                stacks = max(1, min(int(stacks), max(1, b_spec.max_stacks)))
                if not b.active:
                    rem = obs.remaining_s if obs.remaining_s is not None else b_spec.duration_s
                    self.buffs[key] = BuffState(
                        active=True,
                        remaining_s=float(rem),
                        stacks=stacks,
                        source="vision",
                        observed=True,
                        last_change=now,
                    )
                else:
                    refreshed = False
                    if obs.stacks is not None and obs.stacks > b.stacks and b_spec.stack_refresh:
                        refreshed = True
                    if b.remaining_s is not None and b.remaining_s <= 0.0:
                        # Visible after the timer ran out: keep it alive until it disappears.
                        b.remaining_s = 0.75
                    if refreshed:
                        b.remaining_s = b_spec.duration_s
                    if b_spec.stack_refresh:
                        b.stacks = max(b.stacks, stacks)
                    else:
                        b.stacks = 1
                    b.active = True
                    b.observed = True
                    b.source = "vision"
                    if refreshed:
                        b.last_change = now
            else:
                if b.observed:
                    self.buffs[key] = BuffState(
                        active=False,
                        remaining_s=0.0,
                        stacks=0,
                        source="vision",
                        observed=False,
                        last_change=now,
                    )

    def _start_scorch_from_vision(self, now: float, duration_s: float | None = None) -> None:
        duration = duration_s if duration_s is not None else BUFFS["scorching_star"].duration_s
        self.scorch_started_at = now
        self.scorch_active_until = now + duration
        self.scorch_cooldown_until = max(self.scorch_cooldown_until, now + 60.0)
        self.scorch_cycle_id += 1
        self.boost_count = 0
        self.sync_started_at = None
        self.sync_xflame_at = None
        self.xflame_synced_with_scorch = bool(
            self.last_xflame_at is not None
            and 0.0 <= now - self.last_xflame_at <= self._sync_window()
        )
        b = self.buffs["scorching_star"]
        b.active = True
        b.remaining_s = duration
        b.stacks = 1
        b.source = "vision"
        b.observed = True
        b.last_change = now
        self._emit(
            "scorch_start",
            now,
            source="vision",
            xflame_synced=self.xflame_synced_with_scorch,
            cycle=self.scorch_cycle_id,
        )

    # ------------------------------------------------------------------ tokens
    def _add_field_mark(self, now: float) -> None:
        exp = now + self.boost_cfg.precise_mark_duration_s
        cap = max(1, self.boost_cfg.field_marks_target)
        self.field_mark_expiries = [e for e in self.field_mark_expiries if e > now]
        self.field_mark_expiries.append(exp)
        self.field_mark_expiries.sort()
        while len(self.field_mark_expiries) > cap:
            self.field_mark_expiries.pop(0)
        if FIELD_MARK_BUFF not in self.available_buff_keys:
            b = self.buffs[FIELD_MARK_BUFF]
            b.active = True
            b.stacks = min(BUFFS[FIELD_MARK_BUFF].max_stacks, len(self.field_mark_expiries))
            b.remaining_s = max(self.field_mark_expiries) - now
            b.source = "field_marks"
            b.observed = False
            b.last_change = now

    def _refresh_buff_from_pickup(self, spec: TokenSpec, now: float) -> None:
        if not spec.buff or spec.buff not in BUFFS:
            return
        b_spec = BUFFS[spec.buff]
        b = self.buffs[spec.buff]
        if spec.buff == FIELD_MARK_BUFF:
            return  # handled by _add_field_mark
        if spec.buff == "scorching_star":
            return
        if not b.active:
            b.active = True
            b.remaining_s = b_spec.duration_s
            b.stacks = max(1, min(b_spec.max_stacks, spec.buff_stacks))
        else:
            if b_spec.stack_refresh:
                b.remaining_s = b_spec.duration_s
                b.stacks = min(b_spec.max_stacks, max(1, b.stacks) + spec.buff_stacks)
            b.active = True
        b.source = "pickup"
        b.last_change = now

    def apply_pickup(self, key: str, now: float) -> bool:
        """Apply one collected token. Returns True if a pickup refreshed a tracked buff."""
        spec = TOKENS.get(key)
        if spec is None:
            return False
        self.now = now

        if spec.is_field_mark:
            self._add_field_mark(now)
        self._refresh_buff_from_pickup(spec, now)

        if "boost" in spec.counts:
            # Scorch: one boost token triggers it once count is 29 and cooldown is over.
            if not self._scorch_active(now) and now >= self.scorch_cooldown_until:
                if self.boost_count >= 29:
                    self._trigger_scorch(now, source="pickup")
                else:
                    self.boost_count += 1
                    if self.boost_count == 29 and self.sync_started_at is None:
                        self._enter_sync(now)
        if "battle" in spec.counts:
            # X-Flame does not count triggers while its 20 s cooldown is running.
            if now >= self.xflame_cooldown_until:
                if self.battle_count >= 24:
                    self._trigger_xflame(now)
                else:
                    self.battle_count += 1
        return spec.buff is not None

    def _enter_sync(self, now: float) -> None:
        self.sync_started_at = now
        if (
            self.last_xflame_at is not None
            and 0.0 <= now - self.last_xflame_at <= self._sync_window()
        ):
            self.sync_xflame_at = self.last_xflame_at
            self._emit("sync_enter", now, xflame_already_recent=True, age_s=round(now - self.last_xflame_at, 2))
        else:
            self.sync_xflame_at = None
            self._emit("sync_enter", now, xflame_already_recent=False)

    def _trigger_xflame(self, now: float) -> None:
        self.xflame_cooldown_until = now + 20.0
        self.xflame_active_until = now + 2.0
        self.last_xflame_at = now
        self.battle_count = 0
        self._sync_warned = False
        mode = "early"
        if self._scorch_active(now) and not self.xflame_synced_with_scorch:
            elapsed = now - (self.scorch_started_at or now)
            if elapsed <= self.boost_cfg.xflame_late_rescue_s:
                self.xflame_synced_with_scorch = True
                mode = "late_within_scorch"
            else:
                mode = "early_for_next_scorch"
        elif (
            not self._scorch_active(now)
            and self.boost_count >= 29
            and self.sync_started_at is not None
            and now >= self.scorch_cooldown_until
        ):
            self.sync_xflame_at = now
            mode = "paired_before_scorch"
        self._emit("xflame", now, mode=mode, boost_count=self.boost_count, battle_count=0)

    def _trigger_scorch(self, now: float, source: str = "pickup") -> None:
        paired = not self.boost_cfg.sync_xflame
        x_age = None
        if self.boost_cfg.sync_xflame:
            paired = self.sync_xflame_at is not None and 0.0 <= now - self.sync_xflame_at <= self._sync_window()
            if self.sync_xflame_at is not None:
                x_age = now - self.sync_xflame_at
        self.scorch_started_at = now
        self.scorch_active_until = now + BUFFS["scorching_star"].duration_s
        self.scorch_cooldown_until = now + 60.0
        self.scorch_cycle_id += 1
        self.boost_count = 0
        self.sync_started_at = None
        self.sync_xflame_at = None
        self.xflame_synced_with_scorch = paired
        b = self.buffs["scorching_star"]
        b.active = True
        b.remaining_s = BUFFS["scorching_star"].duration_s
        b.stacks = 1
        b.source = "pickup"
        b.last_change = now
        self._emit(
            "scorch_start",
            now,
            source=source,
            xflame_synced=paired,
            xflame_started_before_s=None if x_age is None else round(x_age, 2),
            cycle=self.scorch_cycle_id,
        )
        if not paired:
            self._emit("scorch_unsynced", now, cycle=self.scorch_cycle_id)

    def apply_target_all_hit(self, now: float) -> None:
        """All 3 Target Practice targets were activated: one stack of Precision."""
        spec = BUFFS["precision"]
        b = self.buffs["precision"]
        prev = b.stacks if b.active else 0
        b.active = True
        b.remaining_s = spec.duration_s
        b.stacks = min(spec.max_stacks, prev + 1)
        b.source = "target_practice"
        b.last_change = now
        self._emit("precision_proc", now, stacks=b.stacks)

    def apply_precise_mark_from_target(self, now: float) -> None:
        """Only the purple/farthest target was activated: spawn one Precise Mark."""
        self._add_field_mark(now)
        self._emit("precise_mark_proc", now, field_marks=len(self.field_mark_expiries))

    def apply_hotbar_action(self, action) -> None:
        """Apply a hotbar action from the scheduler (called right after the key press)."""
        buff = (action.meta or {}).get("buff")
        if not buff or buff not in BUFFS:
            return
        now = self.now
        spec = BUFFS[buff]
        b = self.buffs[buff]
        b.active = True
        b.remaining_s = spec.duration_s
        b.stacks = 1
        b.source = "hotbar"
        b.observed = False
        b.last_change = now
        self._emit("hotbar_buff", now, buff=buff, action=action.name, duration_s=spec.duration_s)

    def manual_adjust(self, boost_delta: int = 0, battle_delta: int = 0, now: float | None = None) -> None:
        """Debug helper: change counters by hand during a live session."""
        now = self.now if now is None else now
        self.boost_count = max(0, min(29, self.boost_count + int(boost_delta)))
        self.battle_count = max(0, min(24, self.battle_count + int(battle_delta)))
        if self.boost_count == 29 and self.sync_started_at is None:
            self._enter_sync(now)
        self._emit("manual_adjust", now, boost_count=self.boost_count, battle_count=self.battle_count)

    # ------------------------------------------------------------------ snapshot
    def snapshot(self, now: float, elapsed: float, zones: tuple[Zone, ...] = ()) -> WorldState:
        self.tick(now)
        active = self._scorch_active(now)
        buffs = {key: replace(b) for key, b in self.buffs.items()}
        marks_remaining = tuple(sorted(max(0.0, e - now) for e in self.field_mark_expiries if e > now))

        if FIELD_MARK_BUFF not in self.available_buff_keys:
            if marks_remaining:
                buffs[FIELD_MARK_BUFF] = BuffState(
                    active=True,
                    remaining_s=marks_remaining[-1],
                    stacks=min(BUFFS[FIELD_MARK_BUFF].max_stacks, len(marks_remaining)),
                    source="field_marks",
                    observed=False,
                    last_change=self.buffs[FIELD_MARK_BUFF].last_change,
                )
            elif self.buffs[FIELD_MARK_BUFF].active and self.buffs[FIELD_MARK_BUFF].source == "field_marks":
                buffs[FIELD_MARK_BUFF] = BuffState(
                    active=False, remaining_s=0.0, stacks=0, source="field_marks", observed=False
                )

        scorch_cd = max(0.0, self.scorch_cooldown_until - now)
        x_cd = max(0.0, self.xflame_cooldown_until - now)
        boost_count = self.boost_count
        scorch_ready = boost_count >= 29 and scorch_cd <= 0.0 and not active
        x_valid = self._sync_x_valid(now) and not active
        sync_elapsed = 0.0
        if self.sync_started_at is not None and boost_count >= 29 and not active and scorch_cd <= 0.0:
            sync_elapsed = max(0.0, now - self.sync_started_at)

        if not self.started:
            phase = Phase.IDLE
        elif self.paused:
            phase = Phase.PAUSED
        elif active:
            phase = Phase.SCORCH
        elif scorch_ready:
            phase = Phase.SYNC
        elif scorch_cd > 0.0:
            phase = Phase.COOLDOWN
        else:
            phase = Phase.BUILD

        return WorldState(
            time=now,
            elapsed=elapsed,
            phase=phase,
            buffs=buffs,
            boost_count=boost_count,
            battle_count=self.battle_count,
            xflame_cooldown_s=x_cd,
            xflame_since_s=None if self.last_xflame_at is None else max(0.0, now - self.last_xflame_at),
            scorch_cooldown_s=scorch_cd,
            scorch_elapsed_s=max(0.0, now - self.scorch_started_at) if active and self.scorch_started_at is not None else None,
            field_marks=marks_remaining,
            sync_elapsed_s=sync_elapsed,
            zones=tuple(zones),
            bag_fill=None,
            xflame_started_this_cycle=x_valid,
            xflame_synced_with_scorch=bool(active and self.xflame_synced_with_scorch),
        )
