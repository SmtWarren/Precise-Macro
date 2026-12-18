"""Runtime loop: capture -> recognize -> decide -> act -> log."""

from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable

from .catalog import BUFFS
from .config import Config, config_to_dict
from .input.controller import DryRunController, make_controller
from .models import Action, Phase, ScoredToken, TokenDetection, WorldState
from .planner import TokenPriorityAI
from .scheduler import BoostScheduler
from .state import RedBoostState
from .tracking import BuffUptimeTracker, SessionLogger
from .vision import (
    BuffBarReader,
    CircleZoneDetector,
    TemplateTokenDetector,
    TokenTracker,
    YoloTokenDetector,
    make_screen_source,
    resolve_roi,
)


@dataclass
class SessionResult:
    summary: dict[str, Any]
    jsonl_path: Path
    csv_path: Path
    log_path: Path
    summary_path: Path
    ticks: int
    actions: int
    stop_reason: str


class MacroRuntime:
    """One boost session. Owns vision, state, planner, scheduler, input and logs."""

    def __init__(
        self,
        cfg: Config,
        base_dir: str | Path = ".",
        *,
        frame_source: Any = None,
        controller: Any = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        hook: Callable[[dict[str, Any]], None] | None = None,
        logger: SessionLogger | None = None,
        demo_meta: dict[str, Any] | None = None,
    ):
        self.cfg = cfg
        self.base_dir = Path(base_dir).resolve()
        self.clock = clock
        self.sleep = sleep
        self.hook = hook
        self.demo_meta = demo_meta or {}
        self.ai = TokenPriorityAI(cfg)
        self.allowed_token_keys = set(self.ai.specs.keys())

        # Vision.
        if cfg.vision.backend == "yolo":
            self.token_detector: Any = YoloTokenDetector(cfg.vision, self.base_dir, self.allowed_token_keys)
        else:
            self.token_detector = TemplateTokenDetector(cfg.vision, self.base_dir, self.allowed_token_keys)
        self.buff_reader = BuffBarReader(cfg.vision.buff_bar, self.base_dir, cfg.vision.templates_dir)
        self.zone_detector = CircleZoneDetector(cfg.vision)
        self.tracker = TokenTracker(cfg.vision.track_max_age_s, cfg.vision.track_max_distance_px)

        # Capture and input.
        self.frame_source = frame_source if frame_source is not None else make_screen_source(cfg.capture)
        self.controller = controller if controller is not None else make_controller(cfg)
        self._real_controller: Any = None

        # Logs.
        log_dir = Path(cfg.log_dir)
        if not log_dir.is_absolute():
            log_dir = self.base_dir / log_dir
        self.logger = logger or SessionLogger(log_dir, cfg.session_name)
        self.uptime = BuffUptimeTracker(self.logger, BUFFS, cfg.log_interval_s)
        self.scheduler = BoostScheduler(cfg)

        # Runtime state.
        self.state: RedBoostState | None = None
        self.world: WorldState | None = None
        self.last_frame: Any = None
        self.last_scored: list[ScoredToken] = []
        self.last_hold: ScoredToken | None = None
        self.last_action: Action | None = None
        self.last_hud: dict[str, Any] = {}
        self._last_click_time = -1e18
        self._track_clicked: dict[tuple[str, int | None], float] = {}
        self._last_hold_key: tuple[str, int | None, str] | None = None
        self._last_hold_log_time = -1e18
        self._last_decision_log_elapsed = -1e18
        self._target_play: dict[str, Any] | None = None
        self._actions = 0
        self._ticks = 0
        self._hold_mode = False
        self._stop_requested = False
        self._failure: str | None = None
        self._lock = threading.Lock()

        self.logger.event("session_config", "session configured", config=config_to_dict(cfg))
        self.logger.event("templates_tokens", self.token_detector.describe())
        self.logger.event("templates_buffs", self.buff_reader.describe())
        self.logger.note("Sources: docs/RESEARCH.md | Buff timers are listed in precise_macro/catalog.py")

    # ------------------------------------------------------------------ control
    def set_hold(self, hold: bool) -> None:
        if self._hold_mode != hold:
            self._hold_mode = hold
            self.logger.event("control", "HOLD actions (observation continues)" if hold else "RESUME actions")

    def toggle_hold(self) -> None:
        self.set_hold(not self._hold_mode)

    def request_stop(self) -> None:
        self._stop_requested = True

    @property
    def hold_mode(self) -> bool:
        return self._hold_mode

    @property
    def dry_run_active(self) -> bool:
        return getattr(self.controller, "backend", "") == "dry_run"

    def toggle_dry_run(self) -> None:
        if self.dry_run_active:
            if self._real_controller is None:
                try:
                    from .input.controller import PyDirectInputController

                    self._real_controller = PyDirectInputController(self.cfg)
                except Exception as exc:
                    self.logger.event("control_error", f"Could not enable real input: {exc}")
                    return
            self.controller = self._real_controller
            self.logger.event("control", "DRY RUN OFF: real mouse/keyboard input enabled")
        else:
            self.controller = DryRunController()
            self.logger.event("control", "DRY RUN ON")

    # ------------------------------------------------------------------ helpers
    def _elapsed(self, now: float) -> float:
        assert self.state is not None
        return max(0.0, now - self.state.start_time)

    def _drain_state_events(self, now: float) -> None:
        assert self.state is not None
        elapsed = self._elapsed(now)
        for ev in self.state.drain_events():
            kind = ev.get("kind", "state")
            data = {k: v for k, v in ev.items() if k not in ("kind", "time")}
            ev_time = ev.get("time", now)
            ev_elapsed = max(0.0, ev_time - self.state.start_time)
            messages = {
                "session_state": f"session {data.get('state')}",
                "scorch_start": "SCORCH START" + (" (X-Flame synced)" if data.get("xflame_synced") else " (X-Flame NOT synced)"),
                "scorch_end": "Scorch ended",
                "xflame": f"X-Flame fired ({data.get('mode')})",
                "xflame_resync": "X-Flame fired too early; resyncing before Scorch",
                "sync_enter": "Scorch ready (29/30 boost tokens)",
                "scorch_unsynced": "WARNING: Scorch started without X-Flame",
                "hotbar_buff": f"hotbar buff {data.get('buff')} started",
                "manual_adjust": "counters adjusted manually",
                "precision_proc": f"Precision +1 (x{data.get('stacks')}) from all 3 targets",
                "precise_mark_proc": "Precise Mark placed from the purple target",
            }
            self.logger.event(kind, messages.get(kind, kind), elapsed_s=round(ev_elapsed, 3), **data)

    def _vision_available(self) -> bool:
        return bool(getattr(self.token_detector, "available", False))

    # ------------------------------------------------------------------ actions
    def _execute_hotbar(self, action: Action, now: float) -> WorldState:
        assert self.state is not None
        self.controller.execute(action)
        after = max(now, self.clock())
        self.state.tick(after)
        self.state.apply_hotbar_action(action)
        self._drain_state_events(after)
        world = self.state.snapshot(after, self._elapsed(after), tuple(self.world.zones if self.world else ()))
        self.uptime.ingest(world)
        self._actions += 1
        self.last_action = action
        self.logger.event(
            "action",
            f"hotkey {action.key} for {action.name} x{max(1, action.presses)}",
            elapsed_s=round(world.elapsed, 3),
            action=action.as_dict(),
            phase=world.phase.value,
            boost_count=world.boost_count,
            battle_count=world.battle_count,
        )
        return world

    def _track_key(self, det: TokenDetection) -> tuple[str, int | None]:
        return (det.key, det.track_id)

    def _select_token(self, scored: list[ScoredToken], now: float) -> tuple[ScoredToken | None, str]:
        if now - self._last_click_time + 1e-9 < self.cfg.input.click_cooldown_s:
            return None, "click cooldown"
        for item in scored:
            if item.hold:
                continue
            if item.utility < self.cfg.boost.minimum_pick_utility:
                continue
            key = self._track_key(item.detection)
            last = self._track_clicked.get(key)
            if last is not None and now - last + 1e-9 < self.cfg.input.same_token_cooldown_s:
                continue
            if not self.tracker.is_confirmed(item.detection.track_id, self.cfg.vision.min_hits):
                continue
            return item, ""
        return None, "no eligible token"

    def _execute_token(self, item: ScoredToken, now: float, zones: tuple) -> WorldState:
        assert self.state is not None
        det = item.detection
        action = Action(
            kind="click",
            x=det.cx,
            y=det.cy,
            token_key=det.key,
            track_id=det.track_id,
            score=item.utility,
            reason=item.reason,
            name=item.spec.label,
        )
        self.controller.execute(action)
        after = max(now, self.clock())
        self.state.tick(after)
        self.state.apply_pickup(det.key, after)
        self._drain_state_events(after)
        world = self.state.snapshot(after, self._elapsed(after), zones)
        self._last_click_time = after
        self._track_clicked[self._track_key(det)] = after
        # Keep the cooldown map small.
        if len(self._track_clicked) > 512:
            cutoff = after - 30.0
            self._track_clicked = {k: v for k, v in self._track_clicked.items() if v >= cutoff}
        self.uptime.ingest(world)
        self.uptime.record_token(det.key, world, chosen=True)
        self._actions += 1
        self.last_action = action
        self.logger.event(
            "action",
            f"click {det.key} conf={det.confidence:.2f} utility={item.utility:.1f}: {item.reason}",
            elapsed_s=round(world.elapsed, 3),
            action=action.as_dict(),
            phase=world.phase.value,
            boost_count=world.boost_count,
            battle_count=world.battle_count,
            token_counts_before=dict(self.uptime.token_counts),
        )
        if det.key == "target_practice":
            self._maybe_start_target_play(after, world)
        return world

    # ------------------------------------------------------------------ Target Practice
    def _maybe_start_target_play(self, now: float, world: WorldState) -> None:
        """Choose purple-only (Precise Mark) or all-targets (Precision) after a TP pickup."""
        tp = self.cfg.vision.target_play
        if not tp.enabled or not self.cfg.vision.target_zones.enabled:
            return
        assert self.state is not None
        if tp.activate_outside_scorch_only and world.phase == Phase.SCORCH:
            self.logger.event(
                "target_play_skip",
                "Target Practice target play skipped inside Scorch (protect Flame Heat)",
                elapsed_s=round(world.elapsed, 3),
            )
            return

        # Marks missing or about to expire -> purple target only (Precise Mark).
        marks_needed = len(world.field_marks) < self.cfg.boost.field_marks_target
        if not marks_needed and world.field_marks:
            marks_needed = min(world.field_marks) <= self.cfg.boost.precise_mark_duration_s * 0.25
        prec = world.buff("precision")
        prec_needed = (
            not prec.active
            or prec.stacks < self.cfg.boost.precision_target
            or world.buff_remaining("precision", 5.0) <= BUFFS["precision"].refresh_margin_s
        )

        mode = "skip"
        if tp.mode == "purple_only":
            if tp.use_for_precise_marks and marks_needed:
                mode = "purple"
        elif tp.mode == "all":
            if tp.use_for_precision and prec_needed:
                mode = "all"
        else:  # auto
            if tp.use_for_precise_marks and marks_needed:
                mode = "purple"
            elif tp.use_for_precision and prec_needed:
                mode = "all"
        if mode == "skip":
            return

        self._target_play = {
            "mode": mode,
            "pending": 1 if mode == "purple" else 3,
            "hits": 0,
            "clicked": {},
            "failed": [],
            "current": None,
            "missing_since": None,
            "deadline": now + tp.phase_timeout_s,
            "last_seen": now,
            "started": now,
        }
        self.logger.event(
            "target_play_start",
            f"Target Practice: resolve {'purple target for Precise Mark' if mode == 'purple' else 'all 3 targets for Precision'}",
            elapsed_s=round(world.elapsed, 3),
            mode=mode,
            marks=len(world.field_marks),
            precision_stacks=prec.stacks if prec.active else 0,
        )

    def _finish_target_play(self, now: float, reason: str) -> WorldState:
        assert self.state is not None
        play = self._target_play or {}
        self._target_play = None
        self.logger.event(
            "target_play_end",
            f"Target Practice finished: {reason}",
            elapsed_s=round(self._elapsed(now), 3),
            mode=play.get("mode"),
            hits=play.get("hits", 0),
            pending=play.get("pending"),
        )
        return self.state.snapshot(now, self._elapsed(now), tuple(self.world.zones if self.world else ()))

    def _target_play_step(self, now: float, zones: tuple, world: WorldState) -> tuple[bool, WorldState]:
        """Advance target play for one frame. Returns (was_active, refreshed_world)."""
        assert self.state is not None
        play = self._target_play
        if play is None:
            return False, world
        tp = self.cfg.vision.target_play
        if tp.activate_outside_scorch_only and world.phase == Phase.SCORCH:
            return True, self._finish_target_play(now, "Scorch started; cancelled to protect Flame Heat")
        if now >= play["deadline"]:
            return True, self._finish_target_play(now, "target window timed out")

        cur = play["current"]
        if cur is not None:
            still = any(
                math.hypot(z.x - cur["x"], z.y - cur["y"]) <= max(12.0, cur["r"] * 0.75)
                for z in zones
            )
            if still:
                play["missing_since"] = None
                play["last_seen"] = now
                if now - cur["clicked_at"] > tp.travel_timeout_s:
                    # The character did not reach it in time. Do not retry this spot forever.
                    play["failed"].append((cur["x"], cur["y"]))
                    play["current"] = None
                    self.logger.event(
                        "target_retry",
                        "Target zone still present after travel timeout; skipping this circle",
                        elapsed_s=round(self._elapsed(now), 3),
                        target={"x": cur["x"], "y": cur["y"]},
                    )
                else:
                    return True, world
            else:
                # Require brief absence so a one-frame detector flicker is not counted as a hit.
                if play["missing_since"] is None:
                    play["missing_since"] = now
                    return True, world
                if now - play["missing_since"] < 0.15:
                    return True, world
                play["current"] = None
                play["missing_since"] = None
                play["hits"] += 1
                self.logger.event(
                    "target_hit",
                    f"Target activated ({play['hits']}/{play['pending']})",
                    elapsed_s=round(self._elapsed(now), 3),
                    mode=play["mode"],
                    hits=play["hits"],
                    pending=play["pending"],
                    target={"x": cur["x"], "y": cur["y"]},
                )
                if play["mode"] == "purple":
                    self.state.apply_precise_mark_from_target(now)
                    self._drain_state_events(now)
                    return True, self._finish_target_play(now, "purple target hit: Precise Mark placed")
                if play["hits"] >= play["pending"]:
                    self.state.apply_target_all_hit(now)
                    self._drain_state_events(now)
                    return True, self._finish_target_play(now, "all 3 targets hit: Precision +1")

        # Choose the next unclicked circle. Purple-only mode ignores non-purple targets.
        candidates = []
        for z in zones:
            if play["mode"] == "purple" and z.kind != "precise":
                continue
            key = (z.x, z.y)
            if key in play["clicked"]:
                continue
            if any(math.hypot(z.x - fx, z.y - fy) <= 16.0 for fx, fy in play["failed"]):
                continue
            if any(math.hypot(z.x - cx, z.y - cy) <= 16.0 for cx, cy in play["clicked"]):
                continue
            candidates.append(z)

        if zones:
            play["last_seen"] = now
        if candidates:
            if now - self._last_click_time + 1e-9 < self.cfg.input.click_cooldown_s:
                return True, world
            h, w = self.last_frame.shape[:2]
            x1, y1, x2, y2 = resolve_roi(self.cfg.vision.token_roi, w, h)
            cx, cy = (x1 + x2) * 0.5, (y1 + y2) * 0.5
            target = min(candidates, key=lambda z: (z.x - cx) ** 2 + (z.y - cy) ** 2)
            action = Action(
                kind="click",
                x=target.x,
                y=target.y,
                token_key="target_zone",
                name="Precise target" if target.kind == "precise" else "Target",
                reason=f"target play ({play['mode']})",
                meta={"mode": play["mode"], "kind": target.kind, "radius": target.radius},
            )
            self.controller.execute(action)
            after = max(now, self.clock())
            self._last_click_time = after
            self._actions += 1
            self.last_action = action
            play["clicked"][(target.x, target.y)] = after
            play["current"] = {"x": target.x, "y": target.y, "r": target.radius, "clicked_at": after}
            play["missing_since"] = None
            play["last_seen"] = after
            self.logger.event(
                "action",
                f"click {action.name.lower()} at ({target.x},{target.y}) for target play ({play['mode']})",
                elapsed_s=round(self._elapsed(after), 3),
                action=action.as_dict(),
                phase=world.phase.value,
            )
            self.uptime.ingest(self.state.snapshot(after, self._elapsed(after), zones))
            return True, self.state.snapshot(after, self._elapsed(after), zones)

        if now - play["last_seen"] >= tp.target_wait_s:
            return True, self._finish_target_play(now, "target circles not found; check target_zones HSV settings")
        return True, world

    def _log_decisions(self, scored: list[ScoredToken], world: WorldState) -> None:
        if not scored:
            return
        if world.elapsed - self._last_decision_log_elapsed < 5.0:
            return
        self._last_decision_log_elapsed = world.elapsed
        top = [
            {
                "token": s.detection.key,
                "track_id": s.detection.track_id,
                "utility": round(s.utility, 1),
                "hold": s.hold,
                "reason": s.reason,
                "confidence": round(s.detection.confidence, 2),
            }
            for s in scored[:6]
        ]
        self.logger.event(
            "decisions",
            f"top decisions: {', '.join(d['token'] + (' [hold]' if d['hold'] else '') for d in top[:3])}",
            elapsed_s=round(world.elapsed, 3),
            phase=world.phase.value,
            top=top,
        )

    # ------------------------------------------------------------------ one frame
    def process_frame(self, frame: Any, now: float) -> WorldState:
        assert self.state is not None
        elapsed = self._elapsed(now)
        self.last_frame = frame
        self.state.tick(now)

        # 1. Read the buff bar and update timers/counters with vision.
        observations, available = self.buff_reader.read(frame)
        self.state.update_observations(observations, available, now)

        # 2. Target-zone avoidance and token detection.
        zones = tuple(self.zone_detector.detect(frame))
        raw = self.token_detector.detect(frame)
        tracked = self.tracker.update(raw, now)
        min_hits = max(1, int(self.cfg.vision.min_hits))
        dets = [d for d in tracked if self.tracker.is_confirmed(d.track_id, min_hits)]

        world = self.state.snapshot(now, elapsed, zones)
        self._drain_state_events(now)

        if self._hold_mode:
            held_world = replace(world, phase=Phase.PAUSED)
            self.world = held_world
            self.uptime.ingest(held_world)
            self._update_hud(held_world, [], "HOLD")
            return held_world

        # 2b. Resolve an active Target Practice before other clicks.
        if self._target_play is not None:
            active, target_world = self._target_play_step(now, zones, world)
            if active:
                self.world = target_world
                self.last_scored = []
                self.last_hold = None
                self.uptime.ingest(target_world)
                note = "target play" if self._target_play is not None else "target play finished"
                self._update_hud(target_world, [], note)
                return target_world
            world = target_world

        # 3. Hotbar refreshes have priority over token clicks.
        sched_action = self.scheduler.update(world, self.state.scorch_cycle_id)
        if sched_action is not None:
            world = self._execute_hotbar(sched_action, now)
            self.last_scored = []
            self.last_hold = None
            self._update_hud(world, [], f"hotkey {sched_action.name}")
            return world

        # 4. Utility-AI token ranking.
        h, w = frame.shape[:2]
        x1, y1, x2, y2 = resolve_roi(self.cfg.vision.token_roi, w, h)
        roi_center = ((x1 + x2) * 0.5, (y1 + y2) * 0.5)
        roi_size = (float(x2 - x1), float(y2 - y1))
        scored = self.ai.rank(dets, world, roi_center=roi_center, roi_size=roi_size)
        self.last_scored = scored
        self._log_decisions(scored, world)

        item, why = self._select_token(scored, now)
        if item is not None:
            world = self._execute_token(item, now, zones)
            self.last_hold = None
            self._update_hud(world, scored, f"click {item.spec.label}")
            return world

        # 5. No action. Log a held high-value token once so the reason is visible.
        self.last_hold = next((s for s in scored if s.hold), None)
        if self.last_hold is not None and why != "click cooldown":
            det = self.last_hold.detection
            sig = (det.key, det.track_id, self.last_hold.reason)
            if sig != self._last_hold_key or now - self._last_hold_log_time >= 2.0:
                self._last_hold_key = sig
                self._last_hold_log_time = now
                self.uptime.record_hold(det.key, world, self.last_hold.reason)
                self.logger.event(
                    "hold",
                    f"hold {det.key} (utility {self.last_hold.utility:.1f}): {self.last_hold.reason}",
                    elapsed_s=round(world.elapsed, 3),
                    token=det.key,
                    track_id=det.track_id,
                    utility=round(self.last_hold.utility, 1),
                    reason=self.last_hold.reason,
                    phase=world.phase.value,
                )
        self.world = world
        self.uptime.ingest(world)
        self._update_hud(world, scored, why)
        return world

    # ------------------------------------------------------------------ HUD
    def _xflame_status(self, world: WorldState) -> str:
        if not self.cfg.boost.sync_xflame:
            return "sync off"
        if world.phase == Phase.SCORCH:
            if world.xflame_synced_with_scorch:
                return "paired with Scorch"
            if world.xflame_cooldown_s > 0:
                return f"LATE; next X-Flame cd {world.xflame_cooldown_s:.1f}s"
            return f"LATE; {world.battle_count}/25 battle"
        if world.scorch_ready:
            if world.xflame_started_this_cycle and world.xflame_since_s is not None:
                return f"SYNCED {world.xflame_since_s:.1f}s ago; trigger Scorch"
            if world.xflame_cooldown_s > 0:
                return f"waiting X-Flame cd {world.xflame_cooldown_s:.1f}s"
            return f"building X-Flame {world.battle_count}/25"
        if world.xflame_ready:
            return "X-Flame ready (next battle token)"
        if world.xflame_cooldown_s > 0:
            return f"X-Flame cd {world.xflame_cooldown_s:.1f}s"
        return f"X-Flame {world.battle_count}/25"

    def _uptime_brief(self, world: WorldState) -> dict[str, float]:
        total = max(1e-9, world.elapsed)
        out: dict[str, float] = {}
        for key in ("red_boost", "precision", "precise_mark", "flame_heat", "scorching_star", "star_saw", "pink_petal", "red_petal"):
            out[key] = round(100.0 * self.uptime.stats[key]["active_s"] / total, 1)
        return out

    def _update_hud(self, world: WorldState, scored: list[ScoredToken], note: str) -> None:
        top = [
            {
                "token": s.detection.key,
                "utility": round(s.utility, 1),
                "hold": s.hold,
                "reason": s.reason,
            }
            for s in scored[:4]
        ]
        self.last_hud = {
            "phase": world.phase.value,
            "elapsed": round(world.elapsed, 1),
            "remaining_boost": max(0.0, self.cfg.target_duration_minutes * 60.0 - world.elapsed),
            "boost_count": world.boost_count,
            "battle_count": world.battle_count,
            "xflame_cd": round(world.xflame_cooldown_s, 1),
            "xflame_status": self._xflame_status(world),
            "scorch_ready": world.scorch_ready,
            "scorch_cd": round(world.scorch_cooldown_s, 1),
            "scorch_remaining": None if world.scorch_elapsed_s is None else round(max(0.0, BUFFS["scorching_star"].duration_s - world.scorch_elapsed_s), 1),
            "field_marks": len(world.field_marks),
            "field_marks_target": self.cfg.boost.field_marks_target,
            "precision": world.buff_stacks("precision"),
            "red_boost": world.buff_stacks("red_boost"),
            "precise_mark": world.buff_stacks("precise_mark"),
            "pink_petal": world.buff_stacks("pink_petal"),
            "red_petal": world.buff_stacks("red_petal"),
            "uptime_pct": self._uptime_brief(world),
            "top_tokens": top,
            "held": None if self.last_hold is None else self.last_hold.detection.key,
            "last_action": None if self.last_action is None else self.last_action.as_dict(),
            "note": note,
            "dry_run": self.dry_run_active,
            "held_mode": self._hold_mode,
            "detections": len(self.last_scored) if scored else 0,
            "tokens_seen": len(scored),
            "token_counts": dict(self.uptime.token_counts),
            "upcoming": self.scheduler.upcoming(world),
            "log_jsonl": str(self.logger.jsonl_path),
            "log_csv": str(self.logger.csv_path),
            "log_human": str(self.logger.human_path),
            "summary_path": str(self.logger.summary_path),
        }
        if self.hook is not None:
            try:
                self.hook(self.last_hud)
            except Exception:
                pass

    # ------------------------------------------------------------------ main loop
    def run(self, max_seconds: float | None = None, max_ticks: int | None = None) -> SessionResult:
        if max_seconds is None:
            max_seconds = max(1.0, self.cfg.target_duration_minutes * 60.0)
        start = self.clock()
        self.state = RedBoostState(self.cfg, start)
        self.state.start(start)
        self.scheduler.reset()
        self._drain_state_events(start)
        period = 1.0 / max(0.1, float(self.cfg.loop_hz))
        stop_reason = "max_time"
        ticks = 0
        try:
            while True:
                now = self.clock()
                if self._stop_requested:
                    stop_reason = "stop_requested"
                    break
                if now - start >= max_seconds:
                    stop_reason = "max_time"
                    break
                if max_ticks is not None and ticks >= max_ticks:
                    stop_reason = "max_ticks"
                    break
                frame = self.frame_source.grab()
                world = self.process_frame(frame, now)
                ticks += 1
                self._ticks = ticks
                # Log a sample at the configured interval, even when no action happened.
                sample_world = replace(world, phase=Phase.PAUSED) if self._hold_mode else world
                if self.uptime.due_for_log(sample_world):
                    self.uptime.write_sample(sample_world)
                spent = self.clock() - now
                self.sleep(max(0.0, period - spent))
        except KeyboardInterrupt:
            stop_reason = "keyboard_interrupt"
        except Exception as exc:
            stop_reason = f"error: {type(exc).__name__}: {exc}"
            self._failure = str(exc)
            self.logger.event("error", f"runtime error: {type(exc).__name__}: {exc}", elapsed_s=round(self._elapsed(self.clock()), 3))
        finally:
            end_now = self.clock()
            elapsed = self._elapsed(end_now)
            try:
                if self.state is not None:
                    self.state.tick(end_now)
                    self._drain_state_events(end_now)
                    # Final ingest gives the uptime tracker the last state before summary.
                    final_world = self.state.snapshot(end_now, elapsed, tuple(self.world.zones if self.world else ()))
                    self.uptime.ingest(final_world)
                    self.uptime.write_sample(final_world)
                summary = self.uptime.summary(elapsed)
                summary["extra"].update(
                    {
                        "session_name": self.cfg.session_name,
                        "dry_run": self.cfg.dry_run,
                        "stop_reason": stop_reason,
                        "ticks": ticks,
                        "actions": self._actions,
                        "failure": self._failure,
                    }
                )
                provider = getattr(self.controller, "extra_summary", None)
                if callable(provider):
                    summary["extra"].update(provider())
                if self.demo_meta:
                    summary["extra"]["demo"] = self.demo_meta
                self.logger.summary(summary)
                self.logger.event("session_end", f"session ended: {stop_reason}", elapsed_s=round(elapsed, 3))
            finally:
                try:
                    self.frame_source.close()
                except Exception:
                    pass
                try:
                    self.controller.close()
                except Exception:
                    pass
                self.logger.close()
        return SessionResult(
            summary=summary,
            jsonl_path=self.logger.jsonl_path,
            csv_path=self.logger.csv_path,
            log_path=self.logger.human_path,
            summary_path=self.logger.summary_path,
            ticks=ticks,
            actions=self._actions,
            stop_reason=stop_reason,
        )
