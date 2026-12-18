"""Buff/token uptime tracker and session logs.

Each session writes:
  logs/<session>_<UTC timestamp>.jsonl   full structured log: events, samples, summary
  logs/<session>_<UTC timestamp>.csv     long-format buff samples, easy to open in Excel
  logs/<session>_<UTC timestamp>.log     human-readable event log and final summary
  logs/<session>_<UTC timestamp>.summary.json
"""

from __future__ import annotations

import csv
import json
import threading
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .catalog import BUFFS
from .models import BuffSpec, BuffState, WorldState


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_now() -> str:
    return utc_now().isoformat(timespec="milliseconds")


class SessionLogger:
    def __init__(self, log_dir: str | Path, session_name: str = "red_boost", csv_fields: list[str] | None = None):
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        stamp = utc_now().strftime("%Y%m%d_%H%M%S")
        base = f"{session_name}_{stamp}"
        self.jsonl_path = self.log_dir / f"{base}.jsonl"
        self.csv_path = self.log_dir / f"{base}.csv"
        self.human_path = self.log_dir / f"{base}.log"
        self.summary_path = self.log_dir / f"{base}.summary.json"
        self._lock = threading.Lock()
        self._jsonl = self.jsonl_path.open("w", encoding="utf-8", buffering=1)
        self._human = self.human_path.open("w", encoding="utf-8", buffering=1)
        self._csv_file = self.csv_path.open("w", encoding="utf-8", newline="", buffering=1)
        self._csv_fields = csv_fields or [
            "elapsed_s",
            "wall_time",
            "phase",
            "boost_count",
            "battle_count",
            "buff",
            "active",
            "stacks",
            "remaining_s",
            "source",
        ]
        self._csv = csv.DictWriter(self._csv_file, fieldnames=self._csv_fields, extrasaction="ignore")
        self._csv.writeheader()
        self.closed = False
        self._write_human(f"=== Precise-Macro session {base} started {iso_now()} ===")

    def _write_human(self, text: str) -> None:
        self._human.write(text.rstrip() + "\n")

    def _write_json(self, record: dict[str, Any]) -> None:
        self._jsonl.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")

    def event(self, kind: str, message: str | None = None, **data: Any) -> None:
        if self.closed:
            return
        record = {"type": "event", "wall_time": iso_now(), "kind": kind}
        record.update(data)
        with self._lock:
            self._write_json(record)
            el = data.get("elapsed_s")
            prefix = f"[{el:>8.2f}s] " if isinstance(el, (int, float)) else ""
            msg = message or ""
            extra = ""
            if kind not in ("buff_up", "buff_down"):
                useful = {k: v for k, v in data.items() if k not in ("elapsed_s", "message")}
                if useful:
                    extra = " " + json.dumps(useful, ensure_ascii=False, default=str)
            self._write_human(f"{prefix}{kind}: {msg}{extra}")

    def sample(self, record: dict[str, Any], rows: list[dict[str, Any]]) -> None:
        if self.closed:
            return
        with self._lock:
            self._write_json(record)
            for row in rows:
                self._csv.writerow(row)

    def note(self, text: str) -> None:
        if self.closed:
            return
        with self._lock:
            self._write_human(text)

    def summary(self, summary: dict[str, Any]) -> None:
        if self.closed:
            return
        self.summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
        with self._lock:
            self._write_json({"type": "summary", "wall_time": iso_now(), "summary": summary})
            self._write_human("")
            self._write_human("=== Buff uptime summary ===")
            self._write_human(f"elapsed: {summary.get('elapsed_s', 0):.1f}s")
            self._write_human(f"{'buff':<20} {'uptime':>8} {'target':>8} {'active_s':>9} {'avg_x':>7} {'peak':>5} {'runs':>5}")
            for key, row in summary.get("buffs", {}).items():
                self._write_human(
                    f"{key:<20} {row['uptime_pct']:>7.1f}% {row['target_uptime_pct']:>7.0f}% "
                    f"{row['active_s']:>9.1f} {row['avg_stacks_when_active']:>7.2f} {row['peak_stacks']:>5} {row['sessions']:>5}"
                )

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        for handle in (self._jsonl, self._csv_file, self._human):
            try:
                handle.close()
            except Exception:
                pass


class BuffUptimeTracker:
    """Integrates active time and stacks from every WorldState snapshot."""

    def __init__(
        self,
        logger: SessionLogger,
        specs: dict[str, BuffSpec] | None = None,
        log_interval_s: float = 1.0,
    ):
        self.logger = logger
        self.specs = specs or BUFFS
        self.log_interval_s = max(0.05, float(log_interval_s))
        self.stats: dict[str, dict[str, float]] = {
            key: {
                "active_s": 0.0,
                "stack_seconds": 0.0,
                "sessions": 0,
                "longest_s": 0.0,
                "peak_stacks": 0,
                "first_active_elapsed": None,
                "last_active_elapsed": None,
            }
            for key in self.specs
        }
        self._prev_active: dict[str, bool] = {key: False for key in self.specs}
        self._prev_stacks: dict[str, int] = {key: 0 for key in self.specs}
        self._active_since: dict[str, float | None] = {key: None for key in self.specs}
        self._last_elapsed: float | None = None
        self._last_log_elapsed: float | None = None
        self._last_phase = None
        self._last_counters = (None, None)
        self.token_counts: Counter[str] = Counter()
        self.decision_counts: Counter[str] = Counter()
        self.extra_summary: dict[str, Any] = {}
        self._final_elapsed = 0.0

    def ingest(self, world: WorldState) -> None:
        elapsed = world.elapsed
        dt = 0.0 if self._last_elapsed is None else max(0.0, elapsed - self._last_elapsed)
        self._last_elapsed = elapsed
        self._final_elapsed = max(self._final_elapsed, elapsed)

        for key, stat in self.stats.items():
            prev = self._prev_active[key]
            prev_stacks = self._prev_stacks[key]
            if prev and dt > 0:
                stat["active_s"] += dt
                stat["stack_seconds"] += dt * max(1, prev_stacks)
            b = world.buff(key)
            curr = bool(b.active)
            stacks = max(0, int(b.stacks)) if curr else 0
            if curr and not prev:
                stat["sessions"] += 1
                self._active_since[key] = elapsed
                if stat["first_active_elapsed"] is None:
                    stat["first_active_elapsed"] = elapsed
                self.logger.event(
                    "buff_up",
                    message=f"{self.specs[key].label} active (x{stacks}, {b.source})",
                    elapsed_s=elapsed,
                    buff=key,
                    stacks=stacks,
                    remaining_s=b.remaining_s,
                    source=b.source,
                )
            elif prev and not curr:
                since = self._active_since.get(key)
                if since is not None:
                    stat["longest_s"] = max(stat["longest_s"], elapsed - since)
                stat["last_active_elapsed"] = elapsed
                self._active_since[key] = None
                self.logger.event(
                    "buff_down",
                    message=f"{self.specs[key].label} ended",
                    elapsed_s=elapsed,
                    buff=key,
                )
            elif curr and prev and stacks != prev_stacks:
                self.logger.event(
                    "buff_stacks",
                    message=f"{self.specs[key].label} stacks {prev_stacks} -> {stacks}",
                    elapsed_s=elapsed,
                    buff=key,
                    stacks=stacks,
                    remaining_s=b.remaining_s,
                    source=b.source,
                )
            if curr:
                stat["peak_stacks"] = max(stat["peak_stacks"], stacks)
                stat["last_active_elapsed"] = elapsed
            self._prev_active[key] = curr
            self._prev_stacks[key] = stacks

        if world.phase != self._last_phase:
            self._last_phase = world.phase
            self.logger.event(
                "phase",
                message=f"phase -> {world.phase.value}",
                elapsed_s=elapsed,
                phase=world.phase.value,
                boost_count=world.boost_count,
                battle_count=world.battle_count,
            )
        counters = (world.boost_count, world.battle_count)
        if counters != self._last_counters:
            self._last_counters = counters
            self.logger.event(
                "counters",
                message=f"boost {world.boost_count}/29, battle {world.battle_count}/24",
                elapsed_s=elapsed,
                boost_count=world.boost_count,
                battle_count=world.battle_count,
            )

    def due_for_log(self, world: WorldState) -> bool:
        if self._last_log_elapsed is None:
            return True
        return world.elapsed - self._last_log_elapsed + 1e-9 >= self.log_interval_s

    def write_sample(self, world: WorldState) -> None:
        wall = iso_now()
        rows: list[dict[str, Any]] = []
        buffs_snapshot: dict[str, dict[str, Any]] = {}
        for key, spec in self.specs.items():
            b = world.buff(key)
            remaining = "" if b.remaining_s is None else round(float(b.remaining_s), 2)
            rows.append(
                {
                    "elapsed_s": round(world.elapsed, 3),
                    "wall_time": wall,
                    "phase": world.phase.value,
                    "boost_count": world.boost_count,
                    "battle_count": world.battle_count,
                    "buff": key,
                    "active": int(b.active),
                    "stacks": b.stacks,
                    "remaining_s": remaining,
                    "source": b.source,
                }
            )
            if b.active:
                buffs_snapshot[key] = {
                    "stacks": b.stacks,
                    "remaining_s": None if b.remaining_s is None else round(float(b.remaining_s), 2),
                    "source": b.source,
                }
        record = {
            "type": "sample",
            "wall_time": wall,
            "elapsed_s": round(world.elapsed, 3),
            "phase": world.phase.value,
            "boost_count": world.boost_count,
            "battle_count": world.battle_count,
            "field_marks": len(world.field_marks),
            "xflame_cooldown_s": round(world.xflame_cooldown_s, 2),
            "scorch_cooldown_s": round(world.scorch_cooldown_s, 2),
            "active_buffs": buffs_snapshot,
        }
        self.logger.sample(record, rows)
        self._last_log_elapsed = world.elapsed

    def record_token(self, key: str, world: WorldState, chosen: bool) -> None:
        if not chosen:
            self.decision_counts["held"] += 1
            return
        self.token_counts[key] += 1
        self.decision_counts["picked"] += 1
        self.logger.event("token_pickup", message=key, elapsed_s=world.elapsed, token=key)

    def record_hold(self, key: str, world: WorldState, reason: str) -> None:
        self.decision_counts["held"] += 1
        self.decision_counts[f"held:{key}"] += 1

    def summary(self, elapsed: float | None = None) -> dict[str, Any]:
        total = float(elapsed if elapsed is not None else self._final_elapsed)
        total = max(total, 1e-9)
        buffs: dict[str, Any] = {}
        for key, spec in self.specs.items():
            stat = self.stats[key]
            # Close the last open interval for the summary, without mutating it.
            active_s = stat["active_s"]
            since = self._active_since.get(key)
            if self._prev_active.get(key) and since is not None:
                active_s += max(0.0, total - max(since, self._last_elapsed or since)) if total > (self._last_elapsed or 0) else 0.0
            uptime = 100.0 * active_s / total
            avg_stacks = stat["stack_seconds"] / active_s if active_s > 0 else 0.0
            target_pct = 100.0 * spec.target_uptime
            buffs[key] = {
                "label": spec.label,
                "active_s": round(active_s, 3),
                "uptime_pct": round(uptime, 2),
                "target_uptime_pct": round(target_pct, 1),
                "on_target": bool(spec.target_uptime > 0 and uptime + 0.5 >= target_pct),
                "sessions": int(stat["sessions"]),
                "longest_s": round(stat["longest_s"], 3),
                "avg_stacks_when_active": round(avg_stacks, 2),
                "peak_stacks": int(stat["peak_stacks"]),
                "currently_active": bool(self._prev_active.get(key, False)),
                "first_active_elapsed": stat["first_active_elapsed"],
                "last_active_elapsed": stat["last_active_elapsed"],
            }
        return {
            "generated_wall_time": iso_now(),
            "elapsed_s": round(total, 3),
            "buffs": buffs,
            "token_counts": dict(self.token_counts),
            "decision_counts": dict(self.decision_counts),
            "extra": dict(self.extra_summary),
        }


# --------------------------------------------------------------------------- offline report
def summarize_jsonl(path: str | Path, specs: dict[str, BuffSpec] | None = None) -> dict[str, Any]:
    """Rebuild a buff uptime summary from a session JSONL file (crash-safe report)."""
    specs = specs or BUFFS
    path = Path(path)
    samples: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    summary_record: dict[str, Any] | None = None
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if record.get("type") == "sample":
            samples.append(record)
        elif record.get("type") == "event":
            events.append(record)
        elif record.get("type") == "summary":
            summary_record = record.get("summary")
    if not samples:
        if summary_record:
            return summary_record
        return {"error": "No sample records found", "source": str(path)}

    stats = {
        key: {"active_s": 0.0, "stack_seconds": 0.0, "sessions": 0, "longest_s": 0.0, "peak_stacks": 0,
              "first_active_elapsed": None, "last_active_elapsed": None}
        for key in specs
    }
    prev_active = {key: False for key in specs}
    prev_stacks = {key: 0 for key in specs}
    active_since: dict[str, float | None] = {key: None for key in specs}
    prev_elapsed: float | None = None
    for sample in samples:
        elapsed = float(sample.get("elapsed_s", 0.0))
        active_now = sample.get("active_buffs", {})
        dt = 0.0 if prev_elapsed is None else max(0.0, elapsed - prev_elapsed)
        for key, stat in stats.items():
            if prev_active[key] and dt > 0:
                stat["active_s"] += dt
                stat["stack_seconds"] += dt * max(1, prev_stacks[key])
            entry = active_now.get(key)
            curr = entry is not None
            stacks = int(entry.get("stacks", 1)) if curr else 0
            if curr and not prev_active[key]:
                stat["sessions"] += 1
                active_since[key] = elapsed
                if stat["first_active_elapsed"] is None:
                    stat["first_active_elapsed"] = elapsed
            elif prev_active[key] and not curr:
                since = active_since[key]
                if since is not None:
                    stat["longest_s"] = max(stat["longest_s"], elapsed - since)
                active_since[key] = None
            if curr:
                stat["peak_stacks"] = max(stat["peak_stacks"], stacks)
                stat["last_active_elapsed"] = elapsed
            prev_active[key] = curr
            prev_stacks[key] = stacks
        prev_elapsed = elapsed

    total = max(1e-9, float(samples[-1].get("elapsed_s", 0.0)))
    buffs: dict[str, Any] = {}
    for key, spec in specs.items():
        stat = stats[key]
        active_s = min(total, stat["active_s"])
        uptime = 100.0 * active_s / total
        target_pct = 100.0 * spec.target_uptime
        buffs[key] = {
            "label": spec.label,
            "active_s": round(active_s, 3),
            "uptime_pct": round(uptime, 2),
            "target_uptime_pct": round(target_pct, 1),
            "on_target": bool(spec.target_uptime > 0 and uptime + 0.5 >= target_pct),
            "sessions": int(stat["sessions"]),
            "longest_s": round(stat["longest_s"], 3),
            "avg_stacks_when_active": round(stat["stack_seconds"] / active_s, 2) if active_s > 0 else 0.0,
            "peak_stacks": int(stat["peak_stacks"]),
            "currently_active": bool(prev_active.get(key, False)),
            "first_active_elapsed": stat["first_active_elapsed"],
            "last_active_elapsed": stat["last_active_elapsed"],
        }
    token_counts = Counter()
    decisions = Counter()
    for event in events:
        if event.get("kind") == "token_pickup" and event.get("token"):
            token_counts[event["token"]] += 1
        if event.get("kind") == "decision":
            decisions[event.get("picked") and "picked" or "held"] += 1
    return {
        "generated_wall_time": iso_now(),
        "source": str(path),
        "samples": len(samples),
        "elapsed_s": round(total, 3),
        "buffs": buffs,
        "token_counts": dict(token_counts),
        "decision_counts": dict(decisions),
        "original_summary": summary_record,
    }


def write_report(summary: dict[str, Any], out_dir: str | Path, stem: str = "uptime_report") -> tuple[Path, Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    json_path = out / f"{stem}.json"
    csv_path = out / f"{stem}.csv"
    json_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    fields = ["buff", "label", "uptime_pct", "target_uptime_pct", "on_target", "active_s", "avg_stacks_when_active", "peak_stacks", "sessions", "longest_s"]
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for key, row in summary.get("buffs", {}).items():
            writer.writerow({"buff": key, **row})
    return json_path, csv_path
