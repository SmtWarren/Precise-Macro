"""Utility-AI token planner.

This is the "AI token priorities" layer. It does not use a cloud model. Each visible
token gets a utility score from the current build state, buff timers, Scorch/X-Flame
sync state, target-zone risk, token age and distance. The highest safe score wins.
"""

from __future__ import annotations

import math
from dataclasses import replace

from .catalog import BUFFS, TOKENS
from .config import Config
from .models import (
    BuffState,
    Phase,
    ScoredToken,
    TokenDetection,
    TokenSpec,
    WorldState,
)


class TokenPriorityAI:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.boost = cfg.boost
        self.specs: dict[str, TokenSpec] = {}
        disabled = set(self.boost.disabled_tokens)
        for key, spec in TOKENS.items():
            if key in disabled:
                continue
            spec = replace(spec)
            if key in self.boost.token_priorities:
                spec = replace(spec, base_priority=float(self.boost.token_priorities[key]))
            if key in self.boost.token_min_confidence:
                spec = replace(spec, min_confidence=float(self.boost.token_min_confidence[key]))
            self.specs[key] = spec

    # ------------------------------------------------------------------ helpers
    def _marks_done(self, w: WorldState) -> bool:
        return (
            len(w.field_marks) >= self.boost.field_marks_min_before_scorch
            or w.sync_elapsed_s >= self.boost.max_sync_delay_s
        )

    def _sync_ready_to_trigger(self, w: WorldState) -> bool:
        if not w.scorch_ready:
            return False
        if not self._marks_done(w):
            return False
        if not self.boost.sync_xflame:
            return True
        return bool(w.xflame_started_this_cycle)

    def _in_scorch(self, w: WorldState) -> bool:
        return w.phase == Phase.SCORCH

    # ------------------------------------------------------------------ scoring
    def _score(self, det: TokenDetection, spec: TokenSpec, w: WorldState) -> tuple[float, str, bool]:
        c = self.boost
        key = spec.key
        score = float(spec.base_priority)
        notes: list[str] = []
        hold = False

        in_scorch = self._in_scorch(w)
        scorch_ready = w.scorch_ready
        sync_x = c.sync_xflame
        x_valid = w.xflame_started_this_cycle
        x_ready = w.xflame_ready
        x_cd = max(0.0, w.xflame_cooldown_s)
        x_late = in_scorch and sync_x and not w.xflame_synced_with_scorch
        near_scorch = w.boost_count >= max(0, 29 - c.xflame_hold_boost_margin)
        marks = len(w.field_marks)
        marks_done = self._marks_done(w)
        ready_to_trigger = self._sync_ready_to_trigger(w)

        # ---- boost tokens: Scorch fuel, also normal red/other boost buffs -------
        if "boost" in spec.counts:
            buff_key = spec.buff or key
            st = w.buff(buff_key)
            target = c.red_boost_target if buff_key == "red_boost" else BUFFS.get(buff_key, BUFFS["red_boost"]).max_stacks
            if not st.active:
                score += 36
                notes.append(f"no {BUFFS.get(buff_key, BUFFS['red_boost']).label}")
            elif st.stacks < target:
                score += 20 + 3 * (target - st.stacks)
                notes.append(f"stacks {st.stacks}/{target}")
            elif w.buff_remaining(buff_key, 5.0) <= (BUFFS.get(buff_key).refresh_margin_s if buff_key in BUFFS else 3.0):
                score += 28
                notes.append("expiring")
            else:
                score -= 8
                notes.append("at cap")

            if scorch_ready:
                if not sync_x or x_valid:
                    if not marks_done:
                        score += 35
                        notes.append(f"Scorch ready: finish marks {marks}/{c.field_marks_min_before_scorch}")
                    else:
                        score += 155
                        notes.append("TRIGGER Scorch (X-Flame synced)" if sync_x else "TRIGGER Scorch")
                elif x_ready:
                    score -= 95
                    hold = True
                    notes.append("hold boost: X-Flame is one battle token away")
                elif x_cd > 0:
                    score -= 90
                    hold = True
                    notes.append(f"hold boost: wait for X-Flame cooldown {x_cd:.1f}s")
                else:
                    score -= 85
                    hold = True
                    notes.append(f"hold boost: build X-Flame {w.battle_count}/25")
            elif x_late:
                score -= 25
                notes.append("X-Flame late: finish it first")

        # ---- Target Practice ----------------------------------------------------
        elif key == "target_practice":
            prec = w.buff("precision")
            prec_target = c.precision_target
            if not prec.active:
                score += 38
                notes.append("build Precision")
            elif prec.stacks < prec_target:
                score += 28 + 3 * (prec_target - prec.stacks)
                notes.append(f"Precision {prec.stacks}/{prec_target}")
            elif w.buff_remaining("precision") <= BUFFS["precision"].refresh_margin_s:
                score += 26
                notes.append("refresh Precision")
            else:
                score -= 4

            pm = w.buff("precise_mark")
            if not pm.active:
                score += 22
                notes.append("rebuild Precise Mark buff")
            elif w.buff_remaining("precise_mark") <= BUFFS["precise_mark"].refresh_margin_s:
                score += 16
                notes.append("refresh Precise Mark")

            if marks < c.field_marks_target:
                score += 18 + 4 * (c.field_marks_target - marks)
                notes.append(f"extra mark targets {marks}/{c.field_marks_target}")
            if w.phase == Phase.SYNC and marks < c.field_marks_min_before_scorch and w.sync_elapsed_s < c.max_sync_delay_s:
                score += 55
                notes.append("set 4-5 marks before Scorch")

            if sync_x and scorch_ready and not x_valid:
                if x_ready:
                    if marks_done:
                        score += 175
                        notes.append("fire X-Flame with Scorch ready")
                    else:
                        score += 15
                        notes.append("hold X-Flame trigger: finish marks first")
                        hold = False
                elif w.battle_count >= 22 and x_cd <= 0:
                    score += 90
                    notes.append(f"build X-Flame {w.battle_count}/25")
                elif x_cd > 0.6:
                    score -= 10
            elif sync_x and x_ready and not scorch_ready and near_scorch:
                score -= 100
                hold = True
                notes.append("hold Target Practice: X-Flame ready, wait for Scorch near")
            elif x_late:
                if x_ready:
                    score += 180
                    notes.append("X-Flame LATE: fire now")
                else:
                    score += 85
                    notes.append(f"X-Flame late: build {w.battle_count}/25")

            if in_scorch:
                if not prec.active:
                    score += 24
                    notes.append("SCORCH: rebuild Precision")
                if marks < c.field_marks_min_before_scorch:
                    score += 26
                    notes.append("SCORCH: restore field marks")
                if c.keep_targets_for_refresh and w.buff_stacks("red_boost") >= c.red_boost_target and marks_done:
                    score -= 6

        # ---- other battle tokens (X-Flame fuel) ---------------------------------
        elif "battle" in spec.counts and key != "bear_morph":
            if x_cd > 0.6:
                score -= 24
                notes.append(f"X-Flame cooldown {x_cd:.1f}s")
            elif sync_x and scorch_ready and not x_valid:
                if x_ready:
                    if marks_done:
                        score += 170
                        notes.append("fire X-Flame with Scorch ready")
                    else:
                        score += 10
                        notes.append("finish marks before firing X-Flame")
                elif w.battle_count >= 22:
                    score += 90
                    notes.append(f"build X-Flame {w.battle_count}/25")
                else:
                    score += 8
            elif sync_x and x_ready and not scorch_ready and near_scorch:
                score -= 100
                hold = True
                notes.append("hold battle token: X-Flame ready, Scorch is close")
            elif x_late:
                if x_ready:
                    score += 180
                    notes.append("X-Flame LATE: fire now")
                else:
                    score += 85
                    notes.append(f"X-Flame LATE: build {w.battle_count}/25")
            elif sync_x and not scorch_ready and w.battle_count >= 23 and x_ready:
                score -= 5
                notes.append("X-Flame ready")
            if in_scorch and not x_late:
                score += 6

        # ---- field marks (Precise Marks placed by Vector / Precise Mark tokens) --
        if spec.is_field_mark:
            if marks < c.field_marks_target:
                score += 35 + 5 * (c.field_marks_target - marks)
                notes.append(f"field marks {marks}/{c.field_marks_target}")
            elif w.field_marks and min(w.field_marks) <= c.precise_mark_duration_s * 0.25:
                score += 28
                notes.append("refresh oldest field mark")
            else:
                score -= 12
                notes.append("field marks full")
            if w.phase == Phase.SYNC and marks < c.field_marks_min_before_scorch and w.sync_elapsed_s < c.max_sync_delay_s:
                score += 60
                notes.append("pre-Scorch marks")
            if in_scorch and not w.buff_active("precise_mark"):
                score += 42
                notes.append("SCORCH: no Precise Mark buff")
            elif w.buff_active("precise_mark") and w.buff_remaining("precise_mark") <= BUFFS["precise_mark"].refresh_margin_s:
                score += 20
                notes.append("Precise Mark buff expiring")

        # ---- delayed buffs / Smiley lineup --------------------------------------
        if spec.hold_for_scorch:
            hold = True
            pink_ok = (not c.smiley_requires_pink_petal) or w.buff_active("pink_petal") or w.buff_stacks("pink_petal") > 0
            ignite_buff = 0.0
            if in_scorch:
                if key == "smiley":
                    if pink_ok:
                        score += 165
                        hold = False
                        notes.append("Smiley lineup inside Scorch" + (" + Pink Petal" if w.buff_active("pink_petal") else ""))
                    else:
                        score -= 85
                        notes.append("hold Smiley: wait for Pink Petal")
                elif key == "inspire":
                    score += 115 + min(20.0, 4.0 * max(0, 10 - w.buff_stacks("inspire")))
                    hold = False
                    notes.append("Inspire inside Scorch")
                elif key == "bear_morph":
                    # Bear Morph is also a battle token. If it can fire X-Flame, generic
                    # battle logic above already added the sync bonus.
                    score += 100 if not x_valid else 90
                    hold = False
                    notes.append("Bear Morph inside Scorch")
                elif key == "coconut_combo":
                    score += 105
                    hold = False
                    notes.append("Coconut Combo inside Scorch")
                else:
                    score += 95
                    hold = False
                    notes.append("held buff inside Scorch")
            elif key == "bear_morph":
                # Pre-Scorch pickup is allowed when Bear Morph can fire X-Flame, or X is
                # already fired and only the boost trigger is left.
                if x_ready and scorch_ready:
                    if marks_done:
                        score += 175
                        hold = False
                        notes.append("Bear Morph fires X-Flame with Scorch ready")
                    else:
                        score += 15
                        notes.append("hold Bear Morph: finish marks first")
                elif ready_to_trigger:
                    score += 95
                    hold = False
                    notes.append("Bear Morph just before Scorch")
                else:
                    score -= 85
                    notes.append("hold Bear Morph for Scorch")
            elif key == "coconut_combo":
                if ready_to_trigger:
                    score += 95
                    hold = False
                    notes.append("Coconut Combo just before Scorch")
                else:
                    score -= 85
                    notes.append("hold Coconut Combo for Scorch")
            elif key == "smiley":
                score -= 90
                if not pink_ok:
                    notes.append("hold Smiley: wait for Pink Petal")
                else:
                    notes.append("hold Smiley for Scorch")
            elif key == "inspire":
                score -= 80
                notes.append("hold Inspire for Scorch")
            else:
                score -= 80
                notes.append("hold buff for Scorch")

        # ---- petal and bloom tokens --------------------------------------------
        if spec.category == "petal":
            st = w.buff(key)
            remaining = w.buff_remaining(key, 10.0)
            if key == "pink_petal":
                if not st.active:
                    score += 50
                    notes.append("Pink Petal: enables Smiley x2 BGP")
                elif st.stacks < 100:
                    score += 30 + min(20, st.stacks // 10)
                    notes.append(f"Pink Petal {st.stacks}/100")
                elif remaining <= 2.5:
                    score += 36
                    notes.append("refresh Pink Petal at 100")
                else:
                    score -= 10
                    notes.append("Pink Petal capped")
            elif key == "red_petal":
                if not st.active:
                    score += 34
                    notes.append("start Red Petal stack")
                elif st.stacks < 100:
                    score += 26 + min(20, st.stacks // 10)
                    notes.append(f"Red Petal {st.stacks}/100")
                elif remaining <= 2.5:
                    score += 38
                    notes.append("refresh Red Petal at 100")
                else:
                    score -= 12
                    notes.append("Red Petal capped")
            else:
                target = BUFFS[key].max_stacks if key in BUFFS else 100
                if not st.active:
                    score += 28
                    notes.append(f"new bloom buff: {BUFFS[key].label if key in BUFFS else key}")
                elif st.stacks < target:
                    score += 14 + min(12, st.stacks // 10)
                    notes.append(f"{BUFFS[key].label if key in BUFFS else key} {st.stacks}/{target}")
                elif remaining <= 2.5:
                    score += 20
                    notes.append("refresh petal at 100")
                else:
                    score -= 10
                    notes.append("petal capped")
            if in_scorch:
                score += 4

        elif key == "bloom":
            score += 10 if in_scorch else 0
            notes.append("pop bloom" if not in_scorch else "pop bloom inside Scorch")
            if spec.category == "bloom":
                # Whole-bloom token lifetime is short. Prefer it when it is aging.
                score += min(14.0, det.age_s * 1.5)

        # ---- generic buff tokens (Focus/Haste/Melody/Focus marks etc.) ----------
        if spec.buff and spec.category not in ("boost", "petal", "mark") and not spec.hold_for_scorch and key != "bloom":
            b_spec = BUFFS.get(spec.buff)
            if b_spec:
                st = w.buff(spec.buff)
                if not st.active:
                    score += 28
                    notes.append(f"no {b_spec.label}")
                elif st.stacks < b_spec.max_stacks:
                    score += 12 + 2 * min(10, b_spec.max_stacks - st.stacks)
                    notes.append(f"{b_spec.label} {st.stacks}/{b_spec.max_stacks}")
                elif w.buff_remaining(spec.buff, 5.0) <= b_spec.refresh_margin_s:
                    score += 24
                    notes.append(f"{b_spec.label} expiring")
                else:
                    score -= 8
                    notes.append(f"{b_spec.label} at cap")

        if spec.buff in ("honey_mark", "pollen_mark", "festive_mark") and spec.category == "mark":
            st = w.buff(spec.buff)
            b_spec = BUFFS[spec.buff]
            if not st.active:
                score += 26
                notes.append(f"no {b_spec.label}")
            elif st.stacks < b_spec.max_stacks:
                score += 14 + 4 * (b_spec.max_stacks - st.stacks)
                notes.append(f"{b_spec.label} {st.stacks}/{b_spec.max_stacks}")
            elif w.buff_remaining(spec.buff, 5.0) <= b_spec.refresh_margin_s:
                score += 24
                notes.append(f"{b_spec.label} expiring")
            else:
                score -= 10
                notes.append(f"{b_spec.label} at cap")

        # ---- token expiry urgency ----------------------------------------------
        if spec.token_life_s > 0 and det.age_s > 0:
            score += min(12.0, 12.0 * det.age_s / spec.token_life_s)

        reason = "; ".join(notes[:3]) if notes else spec.category
        return score, reason, hold

    # ------------------------------------------------------------------ public API
    def rank(
        self,
        detections: list[TokenDetection],
        world: WorldState,
        roi_center: tuple[float, float] | None = None,
        roi_size: tuple[float, float] | None = None,
    ) -> list[ScoredToken]:
        best_safe = -1e9
        prelim: list[tuple[TokenDetection, TokenSpec, float, str, bool, bool]] = []

        for det in detections:
            spec = self.specs.get(det.key)
            if spec is None:
                continue
            if det.confidence < max(spec.min_confidence, 0.0):
                continue
            score, reason, hold = self._score(det, spec, world)

            if roi_center and roi_size:
                dx = (det.cx - roi_center[0]) / max(1.0, roi_size[0] * 0.5)
                dy = (det.cy - roi_center[1]) / max(1.0, roi_size[1] * 0.5)
                score -= self.boost.distance_penalty * min(1.5, math.hypot(dx, dy))

            blocked = False
            if self._in_scorch(world) and world.zones and not spec.ignore_target_zones and not hold:
                for zone in world.zones:
                    if zone.contains(det.cx, det.cy, self.boost.target_zone_margin_px):
                        blocked = True
                        break
            if not blocked and not hold:
                best_safe = max(best_safe, score)
            prelim.append((det, spec, score, reason, hold, blocked))

        scored: list[ScoredToken] = []
        for det, spec, score, reason, hold, blocked in prelim:
            if blocked:
                if score >= best_safe + self.boost.zone_override_margin:
                    reason = "target-zone override (large priority gap); " + reason
                    blocked = False
                else:
                    score -= 1000.0
                    reason = "AVOID target zone during Scorch; " + reason
            scored.append(ScoredToken(det, spec, score, reason, hold=hold or blocked))

        scored.sort(key=lambda s: s.utility, reverse=True)
        self._annotate_best_track(scored)
        return scored

    @staticmethod
    def _annotate_best_track(scored: list[ScoredToken]) -> None:
        """For duplicate detections of one token key, mark the best track."""
        best: dict[str, ScoredToken] = {}
        for item in scored:
            if item.hold or item.detection.track_id is None:
                continue
            current = best.get(item.spec.key)
            if current is None or item.utility > current.track_utility:
                if current is not None:
                    current.best_track_id = None
                item.best_track_id = item.detection.track_id
                item.track_utility = item.utility
                best[item.spec.key] = item
            else:
                item.best_track_id = current.best_track_id
                item.track_utility = current.track_utility

    def choose_best(self, scored: list[ScoredToken]) -> ScoredToken | None:
        for item in scored:
            if item.hold:
                continue
            if item.utility < self.boost.minimum_pick_utility:
                continue
            return item
        return None
