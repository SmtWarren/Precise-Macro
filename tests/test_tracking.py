from __future__ import annotations

import csv
import json

import pytest

from precise_macro.catalog import BUFFS
from precise_macro.models import BuffState, Phase, WorldState
from precise_macro.tracking import BuffUptimeTracker, SessionLogger, summarize_jsonl, write_report


def world(elapsed: float, active: dict[str, tuple[int, float]] | None = None) -> WorldState:
    buffs = {key: BuffState() for key in BUFFS}
    for key, (stacks, remaining) in (active or {}).items():
        buffs[key] = BuffState(active=True, stacks=stacks, remaining_s=remaining, source="vision")
    return WorldState(time=elapsed, elapsed=elapsed, phase=Phase.BUILD, buffs=buffs)


def test_uptime_tracker_writes_all_logs_and_summarizes(tmp_path):
    logger = SessionLogger(tmp_path / "logs", "unit")
    tracker = BuffUptimeTracker(logger, log_interval_s=1.0)

    w0 = world(0.0, {"red_boost": (10, 12.0)})
    w1 = world(1.0, {"red_boost": (10, 11.0)})
    w2 = world(2.0)
    w3 = world(3.0)

    tracker.ingest(w0)
    assert tracker.due_for_log(w0) is True
    tracker.write_sample(w0)
    assert tracker.due_for_log(world(0.5)) is False
    assert tracker.due_for_log(world(1.0)) is True
    tracker.ingest(w1)
    tracker.write_sample(w1)
    tracker.ingest(w2)
    tracker.write_sample(w2)
    tracker.record_token("red_boost", w2, chosen=True)
    tracker.record_token("smiley", w2, chosen=False)
    tracker.record_hold("smiley", w2, "wait for Scorch")
    tracker.ingest(w3)
    tracker.write_sample(w3)

    summary = tracker.summary(3.0)
    red = summary["buffs"]["red_boost"]
    assert red["sessions"] == 1
    assert red["peak_stacks"] == 10
    assert red["avg_stacks_when_active"] == pytest.approx(10.0)
    assert red["active_s"] == pytest.approx(2.0)
    assert red["uptime_pct"] == pytest.approx(66.67, abs=0.05)
    assert summary["token_counts"] == {"red_boost": 1}
    assert summary["decision_counts"]["picked"] == 1
    assert summary["decision_counts"]["held"] == 2

    logger.summary(summary)
    logger.close()
    for path in (logger.jsonl_path, logger.csv_path, logger.human_path, logger.summary_path):
        assert path.exists() and path.stat().st_size > 0
    saved = json.loads(logger.summary_path.read_text(encoding="utf-8"))
    assert saved["buffs"]["red_boost"]["uptime_pct"] == pytest.approx(66.67, abs=0.05)

    records = [json.loads(line) for line in logger.jsonl_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    types = [r["type"] for r in records]
    assert "sample" in types and "event" in types and "summary" in types
    kinds = [r["kind"] for r in records if r["type"] == "event"]
    assert "buff_up" in kinds and "buff_down" in kinds and "token_pickup" in kinds

    with logger.csv_path.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 4 * len(BUFFS)
    assert any(row["buff"] == "red_boost" and row["active"] == "1" for row in rows)

    rebuilt = summarize_jsonl(logger.jsonl_path)
    assert rebuilt["elapsed_s"] == pytest.approx(3.0)
    assert rebuilt["buffs"]["red_boost"]["uptime_pct"] == pytest.approx(66.67, abs=0.05)
    assert rebuilt["buffs"]["red_boost"]["sessions"] == 1
    assert rebuilt["token_counts"].get("red_boost") == 1

    json_path, csv_path = write_report(rebuilt, tmp_path / "reports", "unit_report")
    assert json_path.exists() and csv_path.exists()
    report_csv = csv_path.read_text(encoding="utf-8")
    assert "red_boost" in report_csv and "uptime_pct" in report_csv
    report_json = json.loads(json_path.read_text(encoding="utf-8"))
    assert report_json["buffs"]["red_boost"]["active_s"] == pytest.approx(2.0)


def test_summarize_jsonl_without_samples_uses_embedded_summary(tmp_path):
    logger = SessionLogger(tmp_path, "empty")
    logger.summary({"elapsed_s": 1.0, "buffs": {}})
    logger.close()
    rebuilt = summarize_jsonl(logger.jsonl_path)
    assert rebuilt["elapsed_s"] == 1.0
