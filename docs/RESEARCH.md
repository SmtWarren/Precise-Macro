# Research notes: red boost mechanics and recognition patterns

This document records the online and guide research used to shape Precise-Macro. The user's red-boost guide is the baseline; public wiki/guide pages were used to check numbers and edge cases, and public macro projects were used only for feature/recognition concepts. No third-party code or image assets were copied into this repository.

## 1. Synced Scorch + X-Flame

| Mechanic | Finding | How Precise-Macro models it |
| --- | --- | --- |
| Scorching Star activation | Every 30th Boost ability token collected, with a 1-minute cooldown. The counter is "ready" at 29, so the **next** boost token is the 30th and triggers Scorch. | `RedBoostState.boost_count` clamps at 29; a boost pickup at 29 triggers Scorch when the 60s cooldown is over. |
| Scorching Star aura | Lasts 45 seconds and grants major conversion/red-pollen bonuses; the wiki lists +50% Instant Flame Conversion, x2 Red Pollen, x2 Convert Rate, +5 Conversion Links at the base aura, scaling with stacks. It also permanently grants x1.25 Red Field Capacity. | `scorch_active_until = now + 45`; buff-bar `scorching_star` can start/end Scorch by vision. HUD and logs track its uptime. |
| X-Flame activation | Every 25th Battle ability token collected, with a 20s cooldown. It is granted by the Demon Mask and creates 29 flames in an X shape. The counter is "ready" at 24, so the next battle token is the 25th. | `RedBoostState.battle_count` clamps at 24; a battle pickup at 24 triggers X-Flame when the 20s cooldown is over. |
| Battle tokens | Any token that counts as a battle token, including Target Practice and Bear Morph. The catalog marks each token with `counts=("battle",)`. | A Target Practice pickup can both resolve targets and advance the X-Flame counter. |
| Sync window | X-Flame flames need to still be active/pairing when Scorch starts. The guide treats a small gap as synced; the project default tolerance is 2.5s early/late. | `xflame_sync_window_s: 2.5`; an X-Flame started within that window before Scorch marks the Scorch paired. A late X-Flame inside Scorch is "rescued" if it arrives within `xflame_late_rescue_s` (8s). |

**Decision rules derived from this**

- When Scorch is ready (count 29, cooldown over) but X-Flame has not started, **hold boost tokens** so the boost pickup cannot trigger an unsynced Scorch. Use battle tokens/Target Practice to finish and fire X-Flame first.
- When X-Flame is ready (battle count 24, cooldown over) and Scorch is close (boost count within `xflame_hold_boost_margin` of 29), **hold battle tokens** so X-Flame is not wasted early.
- If Scorch is ready and X-Flame was not synced yet, X-Flame can also be fired inside Scorch (late rescue) rather than waiting a whole cycle.
- The guide's manual timing ("Scorch about 4s after X-Flame" or "X-Flame just before the 30th boost token") is represented by this window rather than a fixed sleep, so jitter in token pickup order does not break the pairing.

## 2. Precision, Precise Marks and Target Practice

Sources: the Precise Bee and Buffs & Debuffs wiki pages and the user's guide (see references).

- **Target Practice** (Precise Bee ability) spawns three targets. Activating **all three** collects nearby ability tokens and grants **1 stack of Precision**: +2% Super-Crit Chance per stack, up to **10 stacks**, lasting **60 seconds**.
- With **Gifted Precise Bee**, activating **only the purple (farthest) target** summons a **Precise Mark** on the field. Each mark gives +7% Critical Chance and +7% Super-Crit Chance; the buff stacks up to **3** (21%/21%). The guide also asks for **4–5 field marks** placed around the field, refreshed when they are about to expire.
- Any unactivated target spawns a **Red Boost token** instead, so resolving targets is also a boost-token source.
- **Flame Heat**: standing next to flames from Gathering Flames, X-Flame or Ignite builds Flame Heat up to 20s, up to x2 Red Pollen and +25% Bee Attack. Wiki notes that if the player is shot by Precise Bee while standing on a target, Flame Heat is consumed for instant conversion. This is why the red-boost guide says **do not stand inside target zones while Scorch is active** and why the planner treats target circles as blocked zones during Scorch.

**How Precise-Macro models it**

- `precision_target: 10`, field-mark target 5, minimum marks before Scorch 4, `precise_mark_duration_s: 22` (the buff's mark lifetime depends on bee level; 22s is a practical high-level default; edit it to match yours).
- Before Scorch: if Scorch is ready but marks < 4 and the sync wait has not exceeded `max_sync_delay_s`, Target Practice/precise-mark tokens outrank the Scorch-triggering boost token.
- Mark tokens refresh the oldest mark when count is full and the oldest is near expiry.
- With `vision.target_play.enabled`, a Target Practice pickup triggers purple-only target play when marks are low and all-target play when Precision is low. Inside Scorch, target play is cancelled by default to protect Flame Heat.
- Without OCR or target play, Precision/Precise Mark stacks are inferred from start state, pickups and buff-bar presence (Precise Mark stacks infer from live field marks, capped at 3).

## 3. Delayed buffs, Smiley and petals

- **Bear Morph, Inspire, Coconut Combo and Smiley** are held until Scorch so their multiplicative value lands inside the aura. Bear Morph is also a battle token, so the planner lets it be used just before Scorch if it fires X-Flame or is taken at the trigger.
- **Smiley** needs **Pink Petal** active for x2 BGP in the guide's plan. The project holds Smiley until Pink Petal is active (`smiley_requires_pink_petal: true`).
- **Petals and blooms**: collecting petals from blooms grants stacking petal buffs up to 100 stacks; Pink Petal is the enabler for Smiley, Red Petal is the main red pollen stack. The planner gives Pink Petal high priority until active, then builds toward 100 and refreshes near expiry; other petal tokens are built toward their cap or refreshed near 100. Generic bloom tokens are popped, with a bonus inside Scorch.
- HUD/log keys explicitly highlight Red Boost, Precision, Precise Mark, Flame Heat, Scorching Star, Star Saw, Pink Petal, Red Petal, Bear Morph, Inspire, Coconut Combo and Guiding Star.

## 4. Hotbar / consumable timings

Sources: BSSMeta red boosting guide and Boosting guides, wiki Loaded Dice/Super Smoothie pages.

| Item / buff | Guide / wiki finding | Implementation |
| --- | --- | --- |
| Boost length | 30–40 minutes. 2 Glitters and 2 Super Smoothies; Stingers scale up to ~160 for 40 minutes. | `target_duration_minutes: 40`. |
| Glitter | +100% on the current field, ~15 min; use **first at the start** before Loaded Dice, and **second around 14:45** to extend x4. | `glitter_1` at 0s, `glitter_2` at 885s. |
| Loaded Dice | +300% to 3 random fields; the current field has a 25% bias chance on the first die, +25% per die in a row, guaranteed on the 4th; leaving resets the bias. | `loaded_dice` starts at 1s with `repeat: 2`, `repeat_gap_s: 1.5` (edit repeat to 4 for the guaranteed sequence); cooldown 30s. |
| Field Dice | +100% to one random field; used after the second Glitter to carry the boost toward 40 minutes. | `field_dice` at 887s. |
| Super Smoothie | Big all-round boost; second one at **20:00**. | `super_smoothie_1` at 0s, `super_smoothie_2` at 1200s. |
| Star Saw | Maintained with Stingers; the third Stinger is refunded, and the buff lasts 30s. | `star_saw` when `star_saw_missing`, 3 presses, `cooldown_s: 31`, `min_elapsed_s: 5`; enabled by default but skipped until you bind `key`. |
| Jelly Beans | Optional, 1 per Scorching Star in the guide. | `jelly_beans` on `scorch_start`, max 1 per cycle, cooldown 180s, unbound by default. |
| Festive Beans | Optional Beesmas item; align with Scorch lineup and Pink Petal. | `festive_beans` on `sync_lineup`, requires Pink Petal, 2h cooldown, max 1 per cycle, unbound by default. |

All schedule entries ship with `key: null`, so the scheduler never presses an unknown hotbar slot by accident. Bind keys in `config.yaml` once you know your layout.

## 5. Recognition approach and trade-offs

### Field tokens

- **Template matching (default backend):** alpha-masked normalized squared difference (`TM_SQDIFF_NORMED` with a mask built from PNG alpha above `alpha_threshold`). Each template is resized across the configured `scales` and matched on a downscaled crop (`downscale`). Every local peak above `token_threshold` is a candidate.
- **Cross-key NMS:** all candidates are sorted by confidence and overlapping boxes are suppressed **across all keys**, not only within one key. This fixed the synthetic demo's false `red_petal`/`target_practice` hits on red boost/precise mark icons.
- **Multiple instances:** there can be many identical icons of the same key at the same scale. The detector collects all local maxima instead of only the single best match per template/scale — that was a real bug found in the demo.
- **Tracking:** `TokenTracker` matches detections by key + distance within `track_max_age_s`, assigns IDs, counts hits and exposes `age_s`; `min_hits` avoids one-frame flicker. Planner deduplicates tracks per key and prefers the best utility.
- **Speed:** downscaling the match ROI is the main speed lever. On the 960×540 synthetic demo, downscale 0.5 with 3 scales × 8 tokens runs in ~0.18–0.20s per frame on this VM; full-resolution multi-scale is noticeably slower. On a real 1080p capture use `downscale` ~0.6–0.8 and trim `scales` to the range that matches your camera/resolution.
- **YOLO (optional):** `vision/yolo.py` exists as an alternate detector backend for users who train a model. It is not used by the demo or tested here; no model weights are included.

### Buff bar

- Buff icons are drawn in a fixed row at a known origin with a fixed `icon_size`; the reader scans slots at that stride and matches a small crop (with `search_px` jitter) against each buff template using inset cropping that excludes stack text.
- Stack OCR is optional. Without Tesseract, `BuffObservation.stacks` is `None`; the state machine keeps durations/stacks from pickups, hotbar events and `start_state` and lets the buff bar confirm presence/absence. With `ocr: true`, Tesseract is asked for a short digits/xN string at the bottom of the icon; results are clamped to the buff's max stacks.
- `precise_mark` stacks are additionally inferred from the number of live field marks if OCR is unavailable (capped at 3).

### Target zones

- `vision/zones.py`: HSV thresholding (default purple, plus optional extra ranges), Gaussian blur, Hough circles, then a ring sample to classify `precise` vs other targets. The ring check samples a small radial band (radius ±3 px, 24 angles) because Hough often returns a radius a few pixels inside a thick ring; the initial single-radius check misclassified the synthetic purple ring as a non-precise target.
- Target zones are disabled by default: real UI colors/radii and camera zoom vary. Tune HSV ranges on screenshots before enabling avoidance or target play.
- This project's target-zone idea is simpler and less intrusive than pixel-perfect aim bots; it only blocks clicks on tokens inside a circle and may optionally click the circle centre as a target-play attempt.

### External projects reviewed for concepts

- **Natrux buffbar.py concept:** reading the buff row from fixed icon positions with template matching rather than OCR, with OCR as a fallback for stack counts. Precise-Macro uses the same broad idea with its own implementation and configurable inset/threshold.
- **Doze / Zenith-style macro feature descriptions:** utility/timer-driven token priority, Scorch/X-Flame sync holds, hotbar timers, buff-bar reading and configurable target handling. Only the feature concepts influenced this design; no GPL code or assets were copied, and all recognition templates are user-calibrated.

## 6. Limitations and open issues

1. **No live client validation in this workspace.** Synthetic frames prove the pipeline (draw → capture → detect → track → rank → click → state → log). Real Roblox screenshots, actual cursor focus, anti-cheat/input behavior, UI scale and latency need live calibration.
2. **Movement/aiming is manual.** The macro controls mouse clicks at detected token/target coordinates and hotbar key presses. It does not hold WASD, aim abilities, swing the Dark Scythe, or control when flames are converted; those parts of the red-boost guide remain player actions. The target-play state machine assumes clicking a detected circle activates it and waits for the circle to disappear; this is the least-tested feature.
3. **Templates are required and user-owned.** No game assets are bundled. Buff-bar coordinates depend on HUD scale. Stack counts depend on OCR or accurate `start_state`.
4. **Counter drift is possible.** Scorch/X-Flame counts are inferred from recognized pickups. Missed detections, other players picking boost tokens, game lag, revives or unbound hotbar items can desync timing; use the HUD counters and `start_state` to re-sync.
5. **Precise mark lifetime and petal caps vary by build/update.** Defaults (`precise_mark_duration_s: 22`, targets 10/5, petal stack goal 100) are configurable but may need tuning as the game changes.
6. **ToS/account risk.** Any automation in Roblox can violate game rules. This tool is for educational/personal use on accounts where the user accepts that risk; it makes no claim of being undetectable or safe.

## 7. References

Checked December 2026. Game mechanics can change with updates; verify numbers in-game before relying on them.

- BSSMeta, *Red Hive Boosting* (BSGH/Meta Bee timings and materials): https://bssmeta.org/guides/boosting-red
- BSSMeta, *Boosting Guides* (Glitter, Loaded Dice and field-boost behavior): https://bssmeta.org/guides/boosting
- Bee Swarm Simulator Wiki, *Passive Abilities* (Scorching Star, X-Flame, Star Saw): https://beeswarmsimulatorwiki.com/wiki/passive-abilities
- Bee Swarm Simulator Wiki, *Precise Bee* (Target Practice, Precision, Precise Mark, Flame Heat interaction): https://beeswarmsimulatorwiki.com/wiki/precise-bee
- Bee Swarm Simulator Wiki, *Buffs & Debuffs* (Precision, Precise Mark, Flame Heat, Scorching Star Aura, Inspire): https://beeswarmsimulatorwiki.com/wiki/buffs-debuffs
- Bee Swarm Simulator Wiki, *Flame* (Flame Heat growth and effects): https://beeswarmsimulatorwiki.com/wiki/flame
- Bee Swarm Simulator Wiki, *Bloom* (petals, stacking petal buffs): https://beeswarmsimulatorwiki.com/wiki/bloom
- Bee Swarm Simulator Wiki, *Loaded Dice* (300%, bias mechanism): https://beeswarmsimulatorwiki.com/wiki/loaded-dice
- Bee Swarm Simulator Wiki, *Super Smoothie*: https://beeswarmsimulatorwiki.com/wiki/super-smoothie
- Fandom Bee Swarm Simulator Wiki, *Passive Abilities* (X-Flame every 25th battle token, 20s cooldown, 29 flames; Scorching Star every 30th boost token, 1-minute cooldown, 45s): https://bee-swarm-simulator.fandom.com/wiki/Passive_Abilities
- Fandom Bee Swarm Simulator Wiki, *Buffs & Debuffs*: https://bee-swarm-simulator.fandom.com/wiki/Buffs_%26_Debuffs
- Community user guide baseline: the user-provided red-boost guide (field marks, hold/delay rules, inside-Scorch positioning, hotbar timing).
- Conceptual references only: Natrux `buffbar.py` (fixed-row template buff reading), Doze and Zenith macro feature descriptions (utility token priority and sync holds).
