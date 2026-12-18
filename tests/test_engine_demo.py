from __future__ import annotations

import json
from pathlib import Path

from precise_macro.config import Config
from precise_macro.sim import build_demo_runtime


def test_demo_runs_closed_loop_and_writes_logs(tmp_path):
    seconds = 14.0
    runtime, game, controller = build_demo_runtime(
        Config(), log_dir=str(tmp_path / "logs"), seconds=seconds, seed=11
    )
    result = runtime.run(max_seconds=seconds)
    summary = result.summary
    extra = summary["extra"]

    assert result.stop_reason == "max_time"
    assert extra["synthetic"] is True
    assert extra["synced_scorches"] >= 1
    assert extra["scorch_starts_s"], "Scorch never started"
    assert extra["lineup_outside_scorch"] == {}
    assert extra["sim_missed_clicks"] == 0
    assert extra["sim_hotkeys"] == 0
    collected = extra["tokens_collected_game"]
    assert collected.get("red_boost", 0) >= 1
    assert collected.get("target_practice", 0) >= 1
    assert extra["lineup_in_scorch"].get("smiley", 0) >= 1

    assert summary["buffs"]["scorching_star"]["sessions"] >= 1
    assert summary["buffs"]["precision"]["uptime_pct"] >= 99.0
    assert summary["buffs"]["red_boost"]["uptime_pct"] >= 95.0
    assert summary["buffs"]["precise_mark"]["peak_stacks"] >= 3
    assert summary["buffs"]["flame_heat"]["sessions"] >= 1

    for path in (result.log_path, result.csv_path, result.jsonl_path, result.summary_path):
        p = Path(path)
        assert p.exists() and p.stat().st_size > 0, path

    human = Path(result.log_path).read_text(encoding="utf-8")
    assert "Buff uptime summary" in human
    assert "scorch_start" in human

    records = [
        json.loads(line)
        for line in Path(result.jsonl_path).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    kinds = [r.get("kind") for r in records if r.get("type") == "event"]
    assert "scorch_start" in kinds
    assert "token_pickup" in kinds
    assert any(r.get("type") == "sample" for r in records)
    assert any(r.get("type") == "summary" for r in records)
    scorch_start = [r for r in records if r.get("type") == "event" and r.get("kind") == "scorch_start"][0]
    assert scorch_start["xflame_synced"] is True

    saved_summary = json.loads(Path(result.summary_path).read_text(encoding="utf-8"))
    assert saved_summary["extra"]["synced_scorches"] >= 1
