"""Command-line interface for Precise-Macro."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .catalog import BUFFS, TOKENS, token_key_for_template
from .config import Config, load_config
from .tracking import summarize_jsonl, write_report

DEFAULT_CONFIG = "config.yaml"
HIGHLIGHT_BUFFS = [
    "red_boost",
    "precision",
    "precise_mark",
    "flame_heat",
    "scorching_star",
    "star_saw",
    "pink_petal",
    "red_petal",
    "bear_morph",
    "inspire",
    "coconut_combo",
    "guiding_star",
]


def _load(path: str) -> Config:
    return load_config(path)


def _parse_box(text: str) -> tuple[int, int, int, int]:
    parts = [p.strip() for p in text.replace(" ", "").split(",")]
    if len(parts) != 4:
        raise ValueError("--box must be x1,y1,x2,y2")
    x1, y1, x2, y2 = (int(float(p)) for p in parts)
    if x2 <= x1 or y2 <= y1:
        raise ValueError("--box needs x2 > x1 and y2 > y1")
    return x1, y1, x2, y2


def _print_uptime(summary: dict[str, Any]) -> None:
    buffs = summary.get("buffs", {})
    print(f"{'buff':<18} {'uptime':>8} {'target':>8} {'avg x':>7} {'peak':>5} {'runs':>5}")
    for key in HIGHLIGHT_BUFFS:
        row = buffs.get(key)
        if row:
            print(
                f"{key:<18} {row['uptime_pct']:>7.1f}% {row['target_uptime_pct']:>7.0f}% "
                f"{row['avg_stacks_when_active']:>7.2f} {row['peak_stacks']:>5} {row['sessions']:>5}"
            )


def _print_result(result: Any) -> None:
    summary = result.summary
    extra = summary.get("extra", {})
    print("\n=== Session finished ===")
    print(f"Stop reason: {result.stop_reason} | simulated/real ticks: {result.ticks} | actions: {result.actions}")
    print(f"Elapsed: {summary.get('elapsed_s', 0):.1f}s")
    if extra.get("synthetic"):
        print(f"Scorch starts (s): {extra.get('scorch_starts_s')}")
        print(f"X-Flame starts (s): {extra.get('xflames_s')}")
        print(f"Scorch-X delta (s): {extra.get('scorch_xflame_delta_s')}")
        print(f"Synced Scorches: {extra.get('synced_scorches')}")
        print(f"Lineup in Scorch: {extra.get('lineup_in_scorch')} | outside: {extra.get('lineup_outside_scorch')}")
        print(f"Tokens collected (game): {extra.get('tokens_collected_game')}")
        print(f"Simulated clicks: {extra.get('sim_clicks')} | missed: {extra.get('sim_missed_clicks')}")
    _print_uptime(summary)
    print(f"Tokens picked (tracker): {summary.get('token_counts')}")
    if extra.get("failure"):
        print(f"Failure: {extra['failure']}")
    print("\nLogs:")
    print(f"  event log : {result.log_path}")
    print(f"  JSONL     : {result.jsonl_path}")
    print(f"  CSV       : {result.csv_path}")
    print(f"  summary   : {result.summary_path}")


# --------------------------------------------------------------------------- run
def cmd_run(args: argparse.Namespace) -> int:
    try:
        cfg = _load(args.config)
    except Exception as exc:
        print(f"Config error: {exc}", file=sys.stderr)
        return 2
    if args.minutes is not None:
        if args.minutes <= 0:
            print("--minutes must be positive", file=sys.stderr)
            return 2
        cfg.target_duration_minutes = float(args.minutes)
    if args.real:
        cfg.dry_run = False
    if args.dry_run:
        cfg.dry_run = True
    if args.image:
        cfg.capture.source = "image"
        cfg.capture.image_path = args.image
    if args.monitor is not None:
        cfg.capture.monitor = int(args.monitor)
    try:
        cfg.validate()
    except Exception as exc:
        print(f"Config error: {exc}", file=sys.stderr)
        return 2

    from .engine import MacroRuntime
    from .hotkeys import HotkeyManager

    try:
        runtime: Any = MacroRuntime(cfg, base_dir=".")
    except Exception as exc:
        print(f"Startup error: {exc}", file=sys.stderr)
        return 1
    print(f"Token templates: {runtime.token_detector.describe()}")
    print(f"Buff bar: {runtime.buff_reader.describe()}")
    if not getattr(runtime.token_detector, "available", False):
        print("WARNING: no token templates found. Run 'python -m precise_macro calibrate' and read README.md.")
    print(f"Mode: {'DRY RUN (no real input)' if runtime.dry_run_active else 'REAL INPUT'}")
    print("Keys: F8 resume | F9 hold actions | F10 stop | F7 toggle dry run | Ctrl+C stop")
    if cfg.capture.source == "image":
        max_seconds = args.max_seconds or 1.0
    else:
        max_seconds = args.max_seconds
    manager = None
    if not args.no_hotkeys and cfg.capture.source == "screen":
        manager = HotkeyManager(runtime, cfg)
        if manager.start():
            print("Global hotkeys active.")
        else:
            print(f"Global hotkeys unavailable: {manager.error}")
    try:
        result = runtime.run(max_seconds=max_seconds, max_ticks=args.max_ticks)
    finally:
        if manager is not None:
            manager.stop()
    _print_result(result)
    return 1 if result.stop_reason.startswith("error") else 0


# --------------------------------------------------------------------------- demo
def cmd_demo(args: argparse.Namespace) -> int:
    from .sim import build_demo_runtime

    base_path = Path(args.config)
    try:
        cfg = _load(str(base_path)) if base_path.exists() else Config()
    except Exception as exc:
        print(f"Config error: {exc}", file=sys.stderr)
        return 2
    seconds = float(args.seconds)
    if seconds < 8:
        print("--seconds must be at least 8", file=sys.stderr)
        return 2
    if args.workdir:
        Path(args.workdir).mkdir(parents=True, exist_ok=True)
    runtime, game, controller = build_demo_runtime(
        cfg, log_dir=args.log_dir, seconds=seconds, seed=int(args.seed), workdir=args.workdir
    )
    print("Synthetic closed-loop demo: generated tokens -> OpenCV -> utility AI -> simulated clicks -> logs")
    print(f"Token templates: {runtime.token_detector.describe()}")
    print(f"Buff bar: {runtime.buff_reader.describe()}")
    if args.keep_frame:
        frame = game.grab()
        import cv2

        out = Path(args.log_dir) / "demo_frame.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(out), frame)
        print(f"Saved a sample frame: {out}")
    result = runtime.run(max_seconds=seconds)
    _print_result(result)
    extra = result.summary.get("extra", {})
    if extra.get("synced_scorches", 0) < 1:
        print("WARNING: the demo did not record a synced Scorch. See the event log.")
        return 1
    print("\nDemo check: PASS (at least one Scorch started within the X-Flame sync window).")
    return 0


# --------------------------------------------------------------------------- check
def cmd_check(args: argparse.Namespace) -> int:
    try:
        cfg = _load(args.config)
    except Exception as exc:
        print(f"Config error: {exc}", file=sys.stderr)
        return 2
    from .planner import TokenPriorityAI
    from .vision.buffbar import BuffBarReader
    from .vision.capture import ImageSource
    from .vision.tokens import TemplateTokenDetector

    ai = TokenPriorityAI(cfg)
    detector = TemplateTokenDetector(cfg.vision, ".", allowed_keys=set(ai.specs.keys()))
    reader = BuffBarReader(cfg.vision.buff_bar, ".", cfg.vision.templates_dir)
    print(f"Token templates: {detector.describe()}")
    print(f"Buff bar reader: {reader.describe()}")
    print(f"Planner tokens enabled: {len(ai.specs)} | disabled: {', '.join(sorted(cfg.boost.disabled_tokens)) or 'none'}")
    print(f"Dry run: {cfg.dry_run} | target duration: {cfg.target_duration_minutes} min | sync_xflame: {cfg.boost.sync_xflame}")
    unbound = [s.name for s in cfg.schedules if s.enabled and not s.key]
    if unbound:
        print(f"Schedule items without a hotbar key (will be skipped): {', '.join(unbound)}")
    if not getattr(detector, "available", False):
        print("No token templates loaded. Use 'calibrate' to crop them from screenshots.")
    if args.image:
        try:
            frame = ImageSource(args.image).grab()
        except Exception as exc:
            print(f"Image error: {exc}", file=sys.stderr)
            return 2
        dets = detector.detect(frame)
        obs, available = reader.read(frame)
        print(f"\nImage {args.image}: {frame.shape[1]}x{frame.shape[0]}")
        print(f"Token detections ({len(dets)}):")
        for d in sorted(dets, key=lambda d: (d.key, d.cy, d.cx)):
            print(f"  {d.key:<20} conf={d.confidence:.2f} center=({d.cx},{d.cy}) size={d.w}x{d.h}")
        shown = [f"{k}(x{v.stacks})" if v.stacks is not None else f"{k}(active)" for k, v in obs.items()]
        print(f"Active buffs read ({len(obs)}): {', '.join(shown) or 'none'}")
        print(f"Buff templates available: {', '.join(sorted(available)) or 'none'}")
        if args.out:
            import cv2

            vis = frame.copy()
            for d in dets:
                cv2.rectangle(vis, (d.x, d.y), (d.x + d.w, d.y + d.h), (0, 255, 0), 2)
                cv2.putText(vis, f"{d.key} {d.confidence:.2f}", (d.x, max(12, d.y - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 0), 1, cv2.LINE_AA)
            out = Path(args.out)
            out.parent.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(out), vis)
            print(f"Annotated image saved: {out}")
    else:
        print("Pass --image screenshot.png to test recognition on a real frame.")
    return 0


# --------------------------------------------------------------------------- calibrate
def cmd_calibrate(args: argparse.Namespace) -> int:
    import cv2

    if args.cal_cmd == "list":
        print("Token template names (templates/tokens/<key>.png):")
        print("  " + ", ".join(sorted(TOKENS)))
        print("Buff template names (templates/buffs/<key>.png):")
        print("  " + ", ".join(sorted(BUFFS)))
        return 0
    if args.cal_cmd == "screenshot":
        from .vision.capture import MSSSource

        region = [int(v) for v in args.region.replace(" ", "").split(",")] if args.region else None
        if region is not None and len(region) != 4:
            print("--region must be x,y,w,h", file=sys.stderr)
            return 2
        try:
            frame = MSSSource(args.monitor, region).grab()
        except Exception as exc:
            print(f"Capture error: {exc}", file=sys.stderr)
            return 1
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(out), frame)
        print(f"Saved screenshot {out} ({frame.shape[1]}x{frame.shape[0]})")
        return 0
    if args.cal_cmd == "grid":
        image = cv2.imread(args.image, cv2.IMREAD_COLOR)
        if image is None:
            print(f"Could not read image: {args.image}", file=sys.stderr)
            return 2
        vis = image.copy()
        step = max(10, int(args.step))
        h, w = vis.shape[:2]
        for x in range(0, w, step):
            cv2.line(vis, (x, 0), (x, h), (255, 255, 255), 1)
            if x % (step * 2) == 0:
                cv2.putText(vis, str(x), (x + 2, 12), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (0, 0, 0), 2, cv2.LINE_AA)
                cv2.putText(vis, str(x), (x + 2, 12), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (255, 255, 255), 1, cv2.LINE_AA)
        for y in range(0, h, step):
            cv2.line(vis, (0, y), (w, y), (255, 255, 255), 1)
            if y % (step * 2) == 0:
                cv2.putText(vis, str(y), (2, y + 12), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (0, 0, 0), 2, cv2.LINE_AA)
                cv2.putText(vis, str(y), (2, y + 12), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (255, 255, 255), 1, cv2.LINE_AA)
        out = Path(args.out) if args.out else Path(args.image).with_name(Path(args.image).stem + "_grid.png")
        cv2.imwrite(str(out), vis)
        print(f"Grid image saved: {out}")
        return 0
    if args.cal_cmd == "crop":
        image = cv2.imread(args.image, cv2.IMREAD_UNCHANGED)
        if image is None:
            print(f"Could not read image: {args.image}", file=sys.stderr)
            return 2
        try:
            x1, y1, x2, y2 = _parse_box(args.box)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        h, w = image.shape[:2]
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(w, x2), min(h, y2)
        crop = image[y1:y2, x1:x2]
        if crop.size == 0:
            print("Crop is empty; check --box against the screenshot size", file=sys.stderr)
            return 2
        if args.resize:
            try:
                rw, rh = (int(v) for v in args.resize.lower().split("x"))
            except Exception:
                print("--resize must be WxH, for example 38x38", file=sys.stderr)
                return 2
            crop = cv2.resize(crop, (rw, rh), interpolation=cv2.INTER_AREA)
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(out), crop)
        known = token_key_for_template(out.stem)
        hint = f" (maps to token '{known}')" if known in TOKENS else ""
        print(f"Saved template {out} ({crop.shape[1]}x{crop.shape[0]}){hint}")
        return 0
    print("Unknown calibrate command", file=sys.stderr)
    return 2


# --------------------------------------------------------------------------- report
def cmd_report(args: argparse.Namespace) -> int:
    path = Path(args.jsonl)
    if not path.exists():
        print(f"Log not found: {path}", file=sys.stderr)
        return 2
    summary = summarize_jsonl(path)
    if "error" in summary and not summary.get("buffs"):
        print(summary["error"], file=sys.stderr)
        return 1
    print(f"Report from {path} ({summary.get('samples', '?')} samples, {summary.get('elapsed_s', 0):.1f}s)")
    _print_uptime(summary)
    if args.out_dir:
        json_path, csv_path = write_report(summary, args.out_dir, args.stem or path.stem + "_report")
        print(f"Saved {json_path} and {csv_path}")
    return 0


# --------------------------------------------------------------------------- gui
def cmd_gui(args: argparse.Namespace) -> int:
    try:
        from .gui import launch_gui
    except Exception as exc:
        print(f"GUI unavailable: {exc}", file=sys.stderr)
        return 1
    try:
        launch_gui(args.config)
    except Exception as exc:
        print(f"GUI error: {exc}", file=sys.stderr)
        return 1
    return 0


# --------------------------------------------------------------------------- parser
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m precise_macro",
        description="Red-boost automation for Bee Swarm Simulator: utility-AI token priorities, OpenCV recognition, buff uptime logs.",
    )
    parser.add_argument("--version", action="version", version=f"precise-macro {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="run a live boost session (or replay a screenshot with --image)")
    p_run.add_argument("--config", default=DEFAULT_CONFIG)
    p_run.add_argument("--minutes", type=float, default=None, help="override target_duration_minutes")
    p_run.add_argument("--max-seconds", type=float, default=None, help="hard time limit")
    p_run.add_argument("--max-ticks", type=int, default=None, help=argparse.SUPPRESS)
    p_run.add_argument("--dry-run", action="store_true", help="force dry run (no real input)")
    p_run.add_argument("--real", action="store_true", help="enable real mouse/keyboard input (overrides dry_run: true)")
    p_run.add_argument("--image", default=None, help="read tokens/buffs from one image instead of the screen")
    p_run.add_argument("--monitor", type=int, default=None)
    p_run.add_argument("--no-hotkeys", action="store_true")
    p_run.set_defaults(func=cmd_run)

    p_demo = sub.add_parser("demo", help="run the synthetic closed-loop demo (no game or real input needed)")
    p_demo.add_argument("--config", default=DEFAULT_CONFIG)
    p_demo.add_argument("--seconds", type=float, default=45.0)
    p_demo.add_argument("--seed", type=int, default=11)
    p_demo.add_argument("--log-dir", default="logs")
    p_demo.add_argument("--workdir", default=None, help="folder for generated demo templates (default: temp folder)")
    p_demo.add_argument("--keep-frame", action="store_true", help="save a sample synthetic frame to the log folder")
    p_demo.set_defaults(func=cmd_demo)

    p_check = sub.add_parser("check", help="check config/templates and optionally inspect an image")
    p_check.add_argument("--config", default=DEFAULT_CONFIG)
    p_check.add_argument("--image", default=None)
    p_check.add_argument("--out", default="logs/debug/check.png")
    p_check.set_defaults(func=cmd_check)

    p_cal = sub.add_parser("calibrate", help="make templates from screenshots")
    cal_sub = p_cal.add_subparsers(dest="cal_cmd", required=True)
    c_list = cal_sub.add_parser("list", help="list template names")
    c_list.set_defaults(func=cmd_calibrate)
    c_shot = cal_sub.add_parser("screenshot", help="capture the current screen")
    c_shot.add_argument("--out", default="calibration/screenshot.png")
    c_shot.add_argument("--monitor", type=int, default=1)
    c_shot.add_argument("--region", default=None, help="x,y,w,h in screen pixels")
    c_shot.set_defaults(func=cmd_calibrate)
    c_grid = cal_sub.add_parser("grid", help="overlay a pixel grid on a screenshot")
    c_grid.add_argument("--image", required=True)
    c_grid.add_argument("--out", default=None)
    c_grid.add_argument("--step", type=int, default=50)
    c_grid.set_defaults(func=cmd_calibrate)
    c_crop = cal_sub.add_parser("crop", help="crop one template from a screenshot")
    c_crop.add_argument("--image", required=True)
    c_crop.add_argument("--box", required=True, help="x1,y1,x2,y2 in screenshot pixels")
    c_crop.add_argument("--out", required=True, help="templates/tokens/<key>.png or templates/buffs/<key>.png")
    c_crop.add_argument("--resize", default=None, help="optional WxH (use 38x38 for buff icons)")
    c_crop.set_defaults(func=cmd_calibrate)

    p_rep = sub.add_parser("report", help="rebuild an uptime report from a session JSONL log")
    p_rep.add_argument("--jsonl", required=True)
    p_rep.add_argument("--out-dir", default=None)
    p_rep.add_argument("--stem", default=None)
    p_rep.set_defaults(func=cmd_report)

    p_gui = sub.add_parser("gui", help="open the Tkinter HUD")
    p_gui.add_argument("--config", default=DEFAULT_CONFIG)
    p_gui.set_defaults(func=cmd_gui)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
