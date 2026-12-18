from __future__ import annotations

import json

import cv2
import numpy as np

from precise_macro import cli
from precise_macro.catalog import BUFFS
from precise_macro.config import load_config
from precise_macro.models import BuffState, Phase, WorldState
from precise_macro.tracking import BuffUptimeTracker, SessionLogger


def test_config_yaml_loads_and_is_safe_by_default():
    cfg = load_config("config.yaml")
    assert cfg.dry_run is True
    assert cfg.vision.backend == "template"
    assert cfg.schedules and all(item.key is None for item in cfg.schedules)
    names = {item.name for item in cfg.schedules}
    assert {"glitter_1", "super_smoothie_1", "loaded_dice", "glitter_2", "field_dice", "super_smoothie_2", "star_saw"} <= names


def test_cli_calibrate_list_grid_and_crop(tmp_path, capsys):
    assert cli.main(["calibrate", "list"]) == 0
    out = capsys.readouterr().out
    assert "red_boost" in out and "precision" in out and "flame_heat" in out

    image_path = tmp_path / "shot.png"
    image = np.zeros((120, 160, 3), dtype=np.uint8)
    image[:, :] = (30, 90, 40)
    cv2.circle(image, (80, 60), 22, (30, 30, 210), -1)
    cv2.imwrite(str(image_path), image)

    grid_path = tmp_path / "shot_grid.png"
    assert cli.main(["calibrate", "grid", "--image", str(image_path), "--out", str(grid_path), "--step", "20"]) == 0
    grid = cv2.imread(str(grid_path))
    assert grid is not None and grid.shape[:2] == (120, 160)

    out_path = tmp_path / "templates" / "tokens" / "red_boost.png"
    assert cli.main(
        [
            "calibrate",
            "crop",
            "--image",
            str(image_path),
            "--box",
            "40,20,120,100",
            "--out",
            str(out_path),
            "--resize",
            "38x38",
        ]
    ) == 0
    cropped = cv2.imread(str(out_path), cv2.IMREAD_UNCHANGED)
    assert cropped is not None and cropped.shape[:2] == (38, 38)
    assert "maps to token 'red_boost'" in capsys.readouterr().out


def test_cli_check_config_runs_without_templates(tmp_path, capsys):
    # Config-only check: no --image, so no templates or capture backend are needed.
    assert cli.main(["check", "--config", "config.yaml"]) == 0
    out = capsys.readouterr().out
    assert "Token templates:" in out and "Planner tokens enabled:" in out
    assert "Dry run: True" in out
    assert "Schedule items without a hotbar key" in out


def test_cli_report_rebuilds_uptime_report(tmp_path, capsys):
    logger = SessionLogger(tmp_path / "logs", "cli_unit")
    tracker = BuffUptimeTracker(logger, log_interval_s=1.0)
    buffs0 = {key: BuffState() for key in BUFFS}
    buffs0["red_boost"] = BuffState(active=True, stacks=10, remaining_s=12.0, source="vision")
    w0 = WorldState(time=0.0, elapsed=0.0, phase=Phase.BUILD, buffs=buffs0)
    w1 = WorldState(time=2.0, elapsed=2.0, phase=Phase.BUILD, buffs={key: BuffState() for key in BUFFS})
    tracker.ingest(w0)
    tracker.write_sample(w0)
    tracker.ingest(w1)
    tracker.write_sample(w1)
    logger.summary(tracker.summary(2.0))
    logger.close()

    out_dir = tmp_path / "reports"
    assert cli.main(["report", "--jsonl", str(logger.jsonl_path), "--out-dir", str(out_dir), "--stem", "from_cli"]) == 0
    out = capsys.readouterr().out
    assert "red_boost" in out and "Report from" in out
    assert (out_dir / "from_cli.json").exists() and (out_dir / "from_cli.csv").exists()
    report = json.loads((out_dir / "from_cli.json").read_text(encoding="utf-8"))
    assert report["buffs"]["red_boost"]["uptime_pct"] == 100.0
