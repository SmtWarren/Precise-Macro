"""Frame-to-frame token tracker (stable IDs, age, multi-frame confirmation)."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from ..models import TokenDetection


@dataclass
class _Track:
    track_id: int
    detection: TokenDetection
    first_seen: float
    last_seen: float
    hits: int
    missed: int = 0


class TokenTracker:
    def __init__(self, max_age_s: float = 1.2, max_distance_px: float = 70.0):
        self.max_age_s = float(max_age_s)
        self.max_distance_px = float(max_distance_px)
        self._tracks: dict[int, _Track] = {}
        self._next_id = 1

    def reset(self) -> None:
        self._tracks.clear()
        self._next_id = 1

    def update(self, detections: list[TokenDetection], now: float) -> list[TokenDetection]:
        # Expire old tracks.
        for tid in [tid for tid, tr in self._tracks.items() if now - tr.last_seen > self.max_age_s]:
            del self._tracks[tid]

        unmatched = [tid for tid, tr in self._tracks.items() if now - tr.last_seen <= self.max_age_s]
        results: list[TokenDetection] = []
        # Prefer high-confidence detections when matching.
        for det in sorted(detections, key=lambda d: d.confidence, reverse=True):
            best_tid: int | None = None
            best_dist = 1e18
            for tid in unmatched:
                tr = self._tracks[tid]
                if tr.detection.key != det.key:
                    continue
                dist = math.hypot(det.cx - tr.detection.cx, det.cy - tr.detection.cy)
                limit = min(self.max_distance_px, max(tr.detection.w, tr.detection.h) * 1.1)
                if dist <= limit and dist < best_dist:
                    best_dist = dist
                    best_tid = tid
            if best_tid is None:
                tid = self._next_id
                self._next_id += 1
                tr = _Track(track_id=tid, detection=replace(det, track_id=tid, age_s=0.0), first_seen=now, last_seen=now, hits=1)
                self._tracks[tid] = tr
            else:
                unmatched.remove(best_tid)
                tr = self._tracks[best_tid]
                # Keep the previous box's position smooth and update to the new box.
                tr.detection = replace(det, track_id=best_tid, age_s=max(0.0, now - tr.first_seen))
                tr.last_seen = now
                tr.hits += 1
            results.append(replace(tr.detection, track_id=tr.track_id, age_s=max(0.0, now - tr.first_seen)))
        return results

    def is_confirmed(self, track_id: int | None, min_hits: int) -> bool:
        if track_id is None:
            return True
        tr = self._tracks.get(track_id)
        return bool(tr and tr.hits >= min_hits)

    def hits(self, track_id: int | None) -> int:
        if track_id is None:
            return 0
        tr = self._tracks.get(track_id)
        return int(tr.hits) if tr else 0

    def active_count(self) -> int:
        return len(self._tracks)
