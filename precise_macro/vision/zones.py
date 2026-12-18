"""Optional target-zone detector for avoidance and Target Practice automation."""

from __future__ import annotations

import math

import cv2
import numpy as np

from ..config import VisionConfig
from ..models import Zone
from .capture import resolve_roi


class CircleZoneDetector:
    """Detect colored circular target zones with HSV masking + HoughCircles.

    Disabled by default. Tune on your own screenshots before enabling it in a live boost.
    The base HSV range is normally purple (the farthest target). Extra ranges can cover
    green/yellow targets. A circle whose ring is mostly purple is labelled ``kind='precise'``.
    """

    def __init__(self, cfg: VisionConfig):
        self.cfg = cfg
        self.zcfg = cfg.target_zones
        self.last_error: str | None = None

    def _mask(self, hsv: np.ndarray, lower, upper) -> np.ndarray:
        return cv2.inRange(hsv, np.array(lower, dtype=np.uint8), np.array(upper, dtype=np.uint8))

    def detect(self, frame: np.ndarray, roi: list[float] | None = None) -> list[Zone]:
        if not self.zcfg.enabled or frame is None or frame.size == 0:
            return []
        h, w = frame.shape[:2]
        x1, y1, x2, y2 = resolve_roi(roi or self.cfg.token_roi, w, h)
        crop = frame[y1:y2, x1:x2]
        if crop.size == 0:
            return []
        try:
            hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
            mask = self._mask(hsv, self.zcfg.hsv_lower, self.zcfg.hsv_upper)
            for rng in self.zcfg.extra_hsv_ranges:
                mask = cv2.bitwise_or(mask, self._mask(hsv, rng[0], rng[1]))
            purple_mask = self._mask(hsv, self.zcfg.purple_hsv_lower, self.zcfg.purple_hsv_upper)
            mask = cv2.GaussianBlur(mask, (7, 7), 1.5)
            circles = cv2.HoughCircles(
                mask,
                cv2.HOUGH_GRADIENT,
                dp=1.2,
                minDist=max(1, int(self.zcfg.min_dist)),
                param1=float(self.zcfg.param1),
                param2=float(self.zcfg.param2),
                minRadius=int(self.zcfg.min_radius),
                maxRadius=int(self.zcfg.max_radius),
            )
        except cv2.error as exc:
            self.last_error = str(exc)
            return []
        if circles is None:
            return []

        zones: list[Zone] = []
        ch, cw = purple_mask.shape[:2]
        for circle in np.round(circles[0, :]).astype(int):
            cx, cy, radius = int(circle[0]), int(circle[1]), int(circle[2])
            if radius <= 0:
                continue
            # Sample a small band around the ring: HoughCircles often lands a few pixels
            # inside or outside a thick ring, so a single-radius check is brittle.
            purple_hits = 0
            samples = 0
            for i in range(24):
                ang = 2.0 * math.pi * i / 24
                for dr in (-3, -2, -1, 0, 1, 2, 3):
                    rr = radius + dr
                    px = int(round(cx + rr * math.cos(ang)))
                    py = int(round(cy + rr * math.sin(ang)))
                    if 0 <= px < cw and 0 <= py < ch:
                        samples += 1
                        if purple_mask[py, px] > 0:
                            purple_hits += 1
            kind = "precise" if samples and purple_hits / samples >= self.zcfg.purple_ring_fraction else "target"
            zones.append(Zone(x=x1 + cx, y=y1 + cy, radius=radius, confidence=1.0, kind=kind))
            if len(zones) >= self.zcfg.max_zones:
                break
        return zones
