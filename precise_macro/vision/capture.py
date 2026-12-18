"""Screen capture backends."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import cv2
import numpy as np

from ..config import CaptureConfig


class CaptureError(RuntimeError):
    pass


def resolve_roi(roi: list[float] | tuple[float, ...], width: int, height: int) -> tuple[int, int, int, int]:
    """Convert [x1, y1, x2, y2] fractions into clamped integer pixel coordinates."""
    x1, y1, x2, y2 = roi
    ix1 = max(0, min(width - 1, int(round(x1 * width))))
    iy1 = max(0, min(height - 1, int(round(y1 * height))))
    ix2 = max(ix1 + 1, min(width, int(round(x2 * width))))
    iy2 = max(iy1 + 1, min(height, int(round(y2 * height))))
    return ix1, iy1, ix2, iy2


class MSSSource:
    """Live desktop capture with mss. Returns BGR frames."""

    def __init__(self, monitor: int = 1, region: list[int] | None = None):
        try:
            import mss  # type: ignore
        except Exception as exc:  # pragma: no cover - depends on host packages
            raise CaptureError("mss is not installed. Run: pip install -r requirements.txt") from exc
        self._mss_module = mss
        self._sct: Any = None
        self.monitor = int(monitor)
        self.region = list(region) if region else None

    def _ensure(self) -> Any:
        if self._sct is None:
            self._sct = self._mss_module.mss()
        return self._sct

    def grab(self) -> np.ndarray:
        sct = self._ensure()
        try:
            monitors = sct.monitors
            idx = self.monitor
            if idx < 0 or idx >= len(monitors):
                idx = 1 if len(monitors) > 1 else 0
            if self.region:
                x, y, w, h = self.region
                if w <= 0 or h <= 0:
                    raise CaptureError("capture.region must be [x, y, w, h] with positive w and h")
                mon = {"left": int(x), "top": int(y), "width": int(w), "height": int(h)}
            else:
                mon = monitors[idx]
            shot = sct.grab(mon)
            frame = np.asarray(shot, dtype=np.uint8)[:, :, :3].copy()
            return frame
        except CaptureError:
            raise
        except Exception as exc:
            raise CaptureError(f"Screen capture failed: {exc}") from exc

    def close(self) -> None:
        if self._sct is not None:
            try:
                self._sct.close()
            except Exception:
                pass
            self._sct = None


class ImageSource:
    """Single-image source for offline checks. Coordinates remain in image pixels."""

    def __init__(self, path: str | Path, region: list[int] | None = None):
        self.path = Path(path)
        if not self.path.exists():
            raise CaptureError(f"Image not found: {self.path}")
        self.region = list(region) if region else None
        self._image = cv2.imread(str(self.path), cv2.IMREAD_COLOR)
        if self._image is None:
            raise CaptureError(f"Could not read image: {self.path}")

    def grab(self) -> np.ndarray:
        frame = self._image.copy()
        if self.region:
            x, y, w, h = self.region
            frame = frame[max(0, y): y + h, max(0, x): x + w]
        return frame

    def close(self) -> None:
        return None


def make_screen_source(cfg: CaptureConfig) -> MSSSource | ImageSource:
    if cfg.source == "image":
        if not cfg.image_path:
            raise CaptureError("capture.image_path is required when capture.source is 'image'")
        return ImageSource(cfg.image_path, cfg.region)
    if cfg.source == "screen":
        return MSSSource(cfg.monitor, cfg.region)
    raise CaptureError(f"Unsupported capture.source: {cfg.source}")
