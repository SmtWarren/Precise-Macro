"""Hotbar and lineup scheduler.

Default refresh timings follow the red boost guide:
  0:00    Glitter, Super Smoothie, Loaded Dice
  14:45   second Glitter (keeps x4)
  ~14:47  Field Dice after the second Glitter (40-minute extension)
  20:00   second Super Smoothie
Star Saw is refreshed with three Stinger presses when its buff is missing.
Jelly Beans / Festive Beans are optional and only run when you bind a key.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .config import Config, ScheduleItem
from .models import Action, Phase, WorldState


@dataclass
class _ItemState:
    done: int = 0
    next_at: float | None = None
    last_run_elapsed: float | None = None
    last_cycle: int = -1
    cycle_runs: int = 0
    note_logged: bool = False


@dataclass
class BoostScheduler:
    cfg: Config
    items: list[ScheduleItem] = field(default_factory=list)
    _states: list[_ItemState] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.items:
            self.items = list(self.cfg.schedules)
        self._states = [_ItemState() for _ in self.items]
        for item, st in zip(self.items, self._states):
            if item.when == "at":
                st.next_at = item.at_s

    def reset(self) -> None:
        for item, st in zip(self.items, self._states):
            st.done = 0
            st.next_at = item.at_s if item.when == "at" else None
            st.last_run_elapsed = None
            st.last_cycle = -1
            st.cycle_runs = 0
            st.note_logged = False

    def _cooldown_ok(self, item: ScheduleItem, st: _ItemState, elapsed: float) -> bool:
        if st.last_run_elapsed is None:
            return True
        return elapsed - st.last_run_elapsed + 1e-6 >= item.cooldown_s

    def _eligible(
        self,
        item: ScheduleItem,
        st: _ItemState,
        world: WorldState,
        cycle_id: int,
    ) -> tuple[bool, str]:
        if not item.enabled:
            return False, ""
        elapsed = world.elapsed
        if item.when == "at":
            if st.done >= item.repeat:
                return False, ""
            if st.next_at is None or elapsed + 1e-6 < st.next_at:
                return False, ""
            return True, f"refresh time reached ({item.at_s:.0f}s)"
        if not self._cooldown_ok(item, st, elapsed):
            return False, ""
        if elapsed + 1e-6 < item.min_elapsed_s:
            return False, ""
        if item.when == "scorch_start":
            if world.phase != Phase.SCORCH or world.scorch_elapsed_s is None:
                return False, ""
            if world.scorch_elapsed_s > self.cfg.boost.scorch_start_window_s:
                return False, ""
            if st.last_cycle == cycle_id and (item.max_per_boost == 0 or st.cycle_runs >= item.max_per_boost):
                return False, ""
            return True, "Scorch started"
        if item.when == "sync_lineup":
            if world.phase != Phase.SYNC:
                return False, ""
            marks_done = (
                len(world.field_marks) >= self.cfg.boost.field_marks_min_before_scorch
                or world.sync_elapsed_s >= self.cfg.boost.max_sync_delay_s
            )
            if not marks_done:
                return False, ""
            if self.cfg.boost.sync_xflame and not world.xflame_started_this_cycle:
                return False, ""
            if item.requires_pink_petal and not world.buff_active("pink_petal"):
                return False, ""
            if st.last_cycle == cycle_id and (item.max_per_boost == 0 or st.cycle_runs >= item.max_per_boost):
                return False, ""
            return True, "lineup ready just before Scorch"
        if item.when == "star_saw_missing":
            if world.phase in (Phase.IDLE, Phase.PAUSED, Phase.STOPPED):
                return False, ""
            if world.buff_active("star_saw"):
                return False, ""
            return True, "Star Saw is missing"
        return False, ""

    def update(self, world: WorldState, cycle_id: int) -> Action | None:
        """Return at most one due hotbar action. Unbound items are skipped silently."""
        for idx, (item, st) in enumerate(zip(self.items, self._states)):
            ok, why = self._eligible(item, st, world, cycle_id)
            if not ok:
                continue
            if not item.key:
                continue
            if item.when == "at":
                st.done += 1
                if item.repeat > 1 and st.done < item.repeat:
                    st.next_at = item.at_s + st.done * item.repeat_gap_s
                else:
                    st.next_at = None
            if item.when in ("scorch_start", "sync_lineup"):
                if st.last_cycle != cycle_id:
                    st.last_cycle = cycle_id
                    st.cycle_runs = 0
                st.cycle_runs += 1
            st.last_run_elapsed = world.elapsed
            return Action(
                kind="key",
                key=item.key,
                name=item.name,
                reason=why,
                presses=item.presses,
                press_gap_s=item.press_gap_s or self.cfg.input.press_gap_s,
                meta={"buff": item.buff, "schedule": item.name, "when": item.when},
            )
        return None

    def upcoming(self, world: WorldState) -> list[str]:
        """Short human-readable list for the HUD."""
        out: list[str] = []
        for item, st in zip(self.items, self._states):
            if not item.enabled:
                continue
            if item.when == "at" and st.done < item.repeat and st.next_at is not None:
                remaining = max(0.0, st.next_at - world.elapsed)
                bound = "" if item.key else " (unbound)"
                out.append(f"{item.name} in {remaining:,.0f}s{bound}")
            elif item.when != "at":
                bound = "" if item.key else " (unbound)"
                out.append(f"{item.name} [{item.when}]{bound}")
        return out
