# Precise-Macro

A configurable desktop helper for a Bee Swarm Simulator **red boost**. It combines:

- **Utility-AI token priorities** that rank every visible token from the current buffs, Scorch/X-Flame sync state and target-zone risk.
- **OpenCV recognition** for field tokens (template matching or optional YOLO) and the buff bar (optional Tesseract stack counts).
- **A buff/token uptime tracker** that writes four log files and rebuilds reports offline.
- **Hotbar scheduling** for Glitter, Super Smoothie, Loaded Dice, Field Dice and Star Saw, with optional Jelly Beans / Festive Beans.
- **Optional target handling**: avoid target circles inside Scorch, or click Target Practice targets outside Scorch for Precise Marks/Precision.
- **A Tkinter HUD**, optional global hotkeys (F7/F8/F9/F10), and a synthetic closed-loop demo that runs without Roblox.

> **Read this first**
> - `dry_run: true` is the default. It logs actions but never moves the real mouse or presses real keys.
> - Real input is sent only with `pydirectinput` after you pass `--real` or set `dry_run: false`. Use `--dry-run` to force logging.
> - This is a fan-made automation tool, not affiliated with Onett or Roblox. Automation can violate Roblox/game rules and may get an account restricted. Use only on an account where you accept that risk.
> - The synthetic demo and unit tests pass. The live game path (real capture, real clicks, real target play, hotkeys, HUD) is **not** validated in this workspace because there is no Roblox client or screenshot here. Calibrate and test in dry run first.

## Requirements

- Windows 10/11 for real input (`pydirectinput`) and global hotkeys (`pynput`).
- Python 3.10+.
- Roblox / Bee Swarm Simulator running in a window with a **fixed resolution and UI scale** (Roblox windowed mode is easiest to calibrate).
- Optional: Tesseract binary + `pytesseract` for stack-count OCR (otherwise stacks are inferred from events/start state).
- Optional: `ultralytics` for the YOLO token backend.

## Install

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
# Optional extras:
pip install -e ".[windows]"    # pydirectinput + pynput
pip install -e ".[ocr]"        # pytesseract (also install the Tesseract binary)
pip install -e ".[yolo]"       # ultralytics
pip install -r requirements-dev.txt
```

The core dependencies are PyYAML, numpy, opencv-python-headless and mss. A `.venv` already exists in this workspace; run commands with `.venv/bin/python` on Linux/macOS or `.venv\Scripts\python` on Windows.

## Windows EXE (no Python needed)

Download `PreciseMacro.exe` from the [Releases page](https://github.com/SmtWarren/Precise-Macro/releases/latest) or from the latest GitHub Actions build artifact.

1. Put `PreciseMacro.exe` in its own folder and double-click it. The HUD opens, in dry run mode.
2. On first run the exe writes `config.yaml`, `templates\tokens`, `templates\buffs` and `logs` into that folder.
3. If Windows SmartScreen warns, click **More info** then **Run anyway** (the exe is unsigned).
4. Cut token and buff templates into `templates\tokens` and `templates\buffs` before real play (see `templates\README.md`).

The same exe also works from a terminal. Output goes to that terminal:

```powershell
.\PreciseMacro.exe check --config config.yaml
.\PreciseMacro.exe demo --seconds 45
.\PreciseMacro.exe calibrate screenshot --out calibration\shot.png
.\PreciseMacro.exe run --config config.yaml --real
```

To build it yourself on Windows: run `build_exe.bat`, or run `python -m PyInstaller --noconfirm --clean PreciseMacro.spec`. The result is `dist\PreciseMacro.exe`. GitHub Actions builds and publishes the exe on every push to `main` (`.github/workflows/build-windows.yml`).

## Quick start

```powershell
# 1. Synthetic closed-loop demo: generated tokens -> OpenCV -> AI ranking -> simulated clicks -> logs
python -m precise_macro demo --seconds 45 --keep-frame

# 2. Config/template diagnostics
python -m precise_macro check --config config.yaml

# 3. Open the HUD and press Start (uses config.yaml, dry run by default)
python -m precise_macro gui

# 4. Or run the console session with hotkeys
python -m precise_macro run --config config.yaml --minutes 1 --dry-run

# 5. After calibrating templates and checking the dry-run log, enable real input:
python -m precise_macro run --config config.yaml --real
```

Live controls while `run` is active:

| Key | Action |
| --- | --- |
| F8 | Resume actions after a hold |
| F9 | Hold actions (observation, tracking and logging continue) |
| F10 | Stop the session and write the summary |
| F7 | Toggle dry run / real input |
| Ctrl+C | Stop from the console |

The HUD has the same Start / Hold / Stop / Toggle dry run buttons plus an "Open logs" button. Global hotkeys are provided by `pynput`; if it is missing, `run` prints a warning and continues without them.

### CLI reference

| Command | Purpose |
| --- | --- |
| `demo [--seconds 45] [--seed 11] [--log-dir logs] [--workdir DIR] [--keep-frame]` | Run the synthetic self-contained demo. Generates its own templates in a temp folder unless `--workdir` is given. Exits non-zero if no synced Scorch is recorded. |
| `run --config config.yaml [--minutes N] [--max-seconds S] [--dry-run\|--real] [--image PATH] [--no-hotkeys]` | Run a live/console session. `--image` replays a single screenshot instead of capturing the screen. |
| `check --config config.yaml [--image PATH] [--out logs/debug/check.png]` | Print loaded token/buff templates, planner status and unbound schedule items. With `--image`, print token detections and active buffs and optionally save an annotated image. |
| `calibrate list` | List required token and buff template names. |
| `calibrate screenshot --out calibration/shot.png [--monitor 1] [--region x,y,w,h]` | Capture the desktop with `mss`. |
| `calibrate grid --image calibration/shot.png [--step 50]` | Save a copy with a pixel-coordinate grid. |
| `calibrate crop --image calibration/shot.png --box x1,y1,x2,y2 --out templates/.../key.png [--resize WxH]` | Crop one template. |
| `report --jsonl logs/red_boost_....jsonl [--out-dir logs/reports]` | Rebuild an uptime table/report from a session JSONL log (also works after a crash). |
| `gui [--config config.yaml]` | Open the Tkinter HUD. Requires a display and Tkinter. |

## Configuration

Edit [config.yaml](config.yaml). Every common field has a comment. The main groups are:

### `vision`

- `backend`: `template` (default) or `yolo`.
- `templates_dir`: folder with `tokens/` and `buffs/`.
- `token_roi`: `[x1, y1, x2, y2]` as fractions of the frame. Keep the buff bar and hotbar outside.
- `scales`: template sizes to try relative to the PNG. More scales are slower.
- `downscale`: match on a downscaled copy of the token ROI, then map boxes back to screen pixels. `0.75` is a good default; `1.0` finds smaller tokens, `0.5` is faster.
- `token_threshold`, `nms_iou`, `min_hits`, `track_max_age_s`, `track_max_distance_px`: detection/tracking thresholds.
- `buff_bar`: fixed icon bar position (`x`, `y`, `icon_size`), `threshold`, `search_px`, `inset` (crop that ignores the stack text and background), `max_icons`, `ocr`. Turn on `ocr` only after installing Tesseract; without OCR, stack counts are inferred from pickups/start state.
- `target_zones` and `target_play`: optional and disabled by default. See below.

### `boost`

- `field_marks_target: 5` and `field_marks_min_before_scorch: 4`.
- `precise_mark_duration_s`: assumed lifetime of one field mark; 22s is a reasonable high-level default.
- `precision_target: 10`, `red_boost_target: 10`.
- `sync_xflame: true`: delay the Scorch-triggering boost token until an X-Flame was started within `xflame_sync_window_s`. Set `false` if you do not use a Demon Mask / do not want to hold boost tokens.
- `xflame_hold_boost_margin: 5`: planner holds battle tokens when X-Flame is ready and `boost_count >= 29 - margin`.
- `max_sync_delay_s`: after this long in sync, do not wait more for extra marks.
- `hold_buffs_until_scorch: true`: keeps Bear Morph, Inspire, Coconut Combo and Smiley for Scorch.
- `smiley_requires_pink_petal: true`: Smiley stays held until Pink Petal is active (x2 BGP).
- `zone_override_margin: 9999`: keep high so tokens inside target circles are never clicked during Scorch.
- `disabled_tokens`, `token_priorities`, `token_min_confidence`: quick per-token overrides.

### `schedules`

Hotbar bindings are `null` until you set them. A schedule item with `key: null` is skipped and shown as "(unbound)" in the HUD. Set `key` to the keyboard key that selects the hotbar slot (for example `"1"`), or the key bound to that item.

Default timing model:

| Time / trigger | Item | Notes |
| --- | --- | --- |
| 0:00 | Glitter, Super Smoothie | Glitter first, before dice |
| 0:01 + repeat | Loaded Dice | Default 2 presses, 1.5s apart; add repeats if you want the guaranteed 4th-loaded bias |
| 14:45 | Glitter #2 | Extends the field boost |
| 14:47 | Field Dice | Helps carry the boost to 40 minutes |
| 20:00 | Super Smoothie #2 | Second all-round boost |
| Star Saw missing | 3 Stinger presses | 30s buff; 31s cooldown; skipped for first `min_elapsed_s` seconds |
| Scorch start | Jelly Beans | Optional, max once per Scorch cycle |
| Sync lineup (marks + X-Flame, optional Pink Petal) | Festive Beans | Optional, 2h cooldown |

`when` can be `at`, `scorch_start`, `sync_lineup`, or `star_saw_missing`. `repeat`, `repeat_gap_s`, `cooldown_s`, `presses`, `press_gap_s`, `max_per_boost`, `requires_pink_petal`, `min_elapsed_s` and `enabled` control each item. `buff` (if set) starts/refreshes that buff in the tracker when the key is pressed.

### `start_state`

Resume mid-cycle with `boost_count`, `battle_count` (both clamp to the ready cap), `field_marks` (a count or list of remaining seconds), `scorch_active_s`, `scorch_cooldown_s`, `xflame_cooldown_s`, and `buffs` such as:

```yaml
start_state:
  boost_count: 27
  battle_count: 22
  field_marks: [18, 15]
  buffs:
    red_boost: {active: true, stacks: 10, remaining_s: 12}
    precision: {active: true, stacks: 10, remaining_s: 65}
```

## Calibrating recognition

Templates are **not** shipped with the repo: `templates/tokens/*.png` and `templates/buffs/*.png` are gitignored, and no third-party assets are copied. You must crop your own from your own screenshots (the demo generates its own synthetic templates in a temp folder). See [templates/README.md](templates/README.md) for the full checklist.

1. Start BSS in a fixed-size window in the field you boost in, with tokens visible.
2. Capture a screenshot and a grid:
   ```powershell
   python -m precise_macro calibrate screenshot --out calibration/shot.png
   python -m precise_macro calibrate grid --image calibration/shot.png --step 50
   ```
3. For each token you want recognized, crop its on-screen icon into `templates/tokens/<key>.png` (for example `red_boost.png`, `target_practice.png`, `precise_mark.png`, `smiley.png`, `pink_petal.png`). Crop tightly around the token, roughly its natural size on screen; do not resize token templates. PNG alpha is respected if present (pixels with alpha below `alpha_threshold` are ignored by matching).
   ```powershell
   python -m precise_macro calibrate crop --image calibration/shot.png --box 430,270,476,316 --out templates/tokens/red_boost.png
   ```
4. For the buff bar, take a screenshot where each buff you care about is visible. Crop each icon into `templates/buffs/<buff>.png`, and resize buff icons to `38x38` (or change `buff_bar.icon_size` to your icon size):
   ```powershell
   python -m precise_macro calibrate crop --image calibration/shot.png --box 14,42,52,80 --out templates/buffs/red_boost.png --resize 38x38
   ```
   Set `buff_bar.x` and `buff_bar.y` to the top-left corner of the first buff icon. The bar is scanned at a fixed stride of `icon_size`, with a small `search_px` jitter tolerance. Use `inset` so the "x10" label and empty background do not affect matching.
5. Verify:
   ```powershell
   python -m precise_macro check --config config.yaml --image calibration/shot.png --out logs/debug/check.png
   ```
   Look at `logs/debug/check.png`: green boxes should be on the right tokens with the right key labels. Adjust `token_threshold`, `scales`, `downscale` and `token_roi` if tokens are missed or mislabeled. Adjust `buff_bar.threshold`, `search_px`, `x`, `y` and `inset` if buffs are missed or false-positive.
6. Run dry:
   ```powershell
   python -m precise_macro run --config config.yaml --minutes 1 --dry-run
   ```
   Read the event log (decisions, holds, clicks) and the uptime summary. Confirm the token coordinates match the game before using `--real`.

### Optional target zones and target play

This is off by default because the real target-ring colors and radii depend on your graphics settings. To try it:

1. Enable `vision.target_zones` and tune `hsv_lower`/`hsv_upper` (purple/ farthest target), `extra_hsv_ranges` for other target colors, `min_radius`, `max_radius`, `min_dist`, `param1`, `param2`. Use `check --image` while watching the debug output.
2. With only `target_zones.enabled`, the planner still avoids clicking tokens inside target circles during Scorch (`zone_override_margin` keeps this strict).
3. To let the macro click targets after a Target Practice pickup, enable `vision.target_play`. `auto` chooses the purple target when field marks are missing/expiring (for a Precise Mark) and all three targets otherwise (for Precision). It is cancelled if Scorch starts. It assumes clicking the detected circle at its screen position activates it and waits for the circle to vanish; if a circle stays visible past `travel_timeout_s`, that spot is skipped. This behavior needs live tuning and was not exercised against the real game UI.

**Not automated:** movement/WASD, aiming, bee abilities, Dark Scythe swings, or letting flames sit before converting. Keep your character in position; the macro controls mouse clicks for tokens/targets and hotbar key presses. See [docs/RESEARCH.md](docs/RESEARCH.md#limitations-and-open-issues).

## How it works

| Module | Responsibility |
| --- | --- |
| `precise_macro/catalog.py` | All token specs (priority, counts, buff, hold flags, min confidence) and buff specs (duration, cap, target uptime, refresh margin). Edit here to add a token or change a rule. |
| `precise_macro/planner.py` | `TokenPriorityAI`: deterministic utility scorer. Handles boost-token holds, battle-token holds, mark-first order, delayed lineup, Smiley+Pink Petal, target-zone avoidance, distance and expiry urgency. |
| `precise_macro/state.py` | `RedBoostState`: Scorch/X-Flame token counting and cooldowns, buff timers, field marks, buff-bar fusion, sync pairing/late-rescue logic. |
| `precise_macro/engine.py` | `MacroRuntime`: capture -> buff bar -> tokens -> tracker -> zones -> planner -> action -> logs/HUD. Target play state machine. |
| `precise_macro/scheduler.py` | `BoostScheduler`: time/trigger-based hotbar actions and upcoming list. |
| `precise_macro/tracking.py` | `SessionLogger`, `BuffUptimeTracker`, JSONL offline summarizer and report writer. |
| `precise_macro/vision/` | Capture (`mss`/image), token detector (template/YOLO), buff bar reader, token tracker, target-zone detector. |
| `precise_macro/input/controller.py` | `DryRunController` and `PyDirectInputController` (real input only when dry run is off). |
| `precise_macro/hotkeys.py`, `gui.py`, `cli.py` | Global hotkeys, Tkinter HUD, command-line interface. |
| `precise_macro/sim.py` | Synthetic closed-loop demo: draws icons/field, renders a buff bar, applies simulated clicks and measures whether Scorch and X-Flame paired. |

### Decision rules in brief

- **Scorch:** the 30th boost token (counter at 29) triggers Scorch if the 60s cooldown is over. Its aura lasts 45s.
- **X-Flame:** the 25th battle token (counter at 24) triggers X-Flame if the 20s cooldown is over. Target Practice counts as a battle token.
- **Sync hold:** while Scorch is ready and X-Flame has not started, boost tokens are held; the planner uses battle tokens (including Target Practice) to build/fire X-Flame. X-Flame started within `xflame_sync_window_s` of the Scorch trigger marks the Scorch as synced.
- **Reverse hold:** when X-Flame is ready and boost count is near 29, battle tokens are held so a boost token can trigger Scorch first.
- **Marks first:** if Scorch is ready but fewer than 4 field marks are active (and the sync wait has not timed out), mark/target tokens outrank the Scorch trigger.
- **Delayed buffs:** Bear Morph, Inspire, Coconut Combo and Smiley are held outside Scorch. Smiley additionally requires Pink Petal if configured. Bear Morph may be taken just before Scorch if it fires the X-Flame or is ready right before the trigger.
- **Inside Scorch:** zone membership blocks tokens (and held-lineup tokens) inside target circles unless the score gap exceeds `zone_override_margin`. Smiley/Inspire/Bear Morph/Coconut Combo get large bonuses. Freshness/rebuild logic keeps Precision, Precise Mark and marks alive.
- **Petals/blooms:** Pink Petal is valued first to enable Smiley x2 BGP; Red Petal and other petal buffs are built toward 100 stacks and refreshed near expiry.

## Logs and reports

Every session writes to `logs/`:

- `red_boost_YYYYMMDD_HHMMSS.log` - human-readable event log and final uptime table.
- `red_boost_YYYYMMDD_HHMMSS.jsonl` - structured events, per-interval samples and the final summary. Used by `report` after a crash.
- `red_boost_YYYYMMDD_HHMMSS.csv` - long-format buff samples (one row per buff per interval) for Excel/pandas.
- `red_boost_YYYYMMDD_HHMMSS.summary.json` - buff uptime summary.

The summary includes uptime %, target uptime, average stacks while active, peak stacks, sessions, token pickup counts and decision/hold counts. Rebuild a report offline:

```powershell
python -m precise_macro report --jsonl logs/red_boost_YYYYMMDD_HHMMSS.jsonl --out-dir logs/reports
```

## Tests

```powershell
pip install -r requirements-dev.txt
python -m pytest
```

The 33-test suite covers the planner rules, state machine/timers/sync, scheduler, tracker/logs/offline report, synthetic token/buff recognition, token tracker, purple target-zone detection, CLI calibration/report paths, config validation, and an end-to-end synthetic demo run. The demo test reads generated frames with OpenCV, clicks simulated tokens, triggers a synced Scorch, and checks the four log files.

## Limitations

- **No live Roblox validation in this workspace.** Real screenshots, live clicks, real target play, global hotkeys and the Tkinter HUD are untested here. Treat the first live sessions as calibration runs.
- Token recognition depends on your own templates, resolution and UI scale. Game updates, camera zoom, overlaps and effects can hide tokens; tracking needs `min_hits` frames.
- Without OCR, stack counts come from the buff bar icon being present plus pickup/start-state inference. Enable Tesseract OCR for x10/x3 labels, or pass correct `start_state` values.
- The macro only clicks tokens/targets and presses hotbar keys; it does not walk, aim, use Dark Scythe, or control bees. World interaction timing (flames sitting ~4s, standing in Scorch safe spots, avoiding target circles while moving) remains manual.
- The buff-bar scan uses a fixed grid for the standard UI. A different HUD scale or UI layout needs `buff_bar.x`, `y`, `icon_size` and `inset` recalibration.
- Scorch/X-Flame timing is modeled from token counts and buff-bar evidence. Network latency, other players' tokens, revives or missed detections can desync the counters; use `start_state` and the HUD to re-sync.

## Sources and more detail

Research notes, mechanics findings, recognition trade-offs and source links are in [docs/RESEARCH.md](docs/RESEARCH.md). Template checklists are in [templates/README.md](templates/README.md).
