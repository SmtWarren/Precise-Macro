"""Optional YOLO token detector.

Use this when you have trained an Ultralytics model (for example from Roboflow
annotations of your own screenshots) and saved it as models/tokens.pt. Class names
must match token keys or aliases, such as ``red_boost``, ``target_practice``,
``precise_mark``, ``bear_morph``, ``smiley`` and ``pink_petal``.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from ..catalog import token_key_for_template
from ..config import VisionConfig
from ..models import TokenDetection
from .capture import resolve_roi


class YoloTokenDetector:
    def __init__(self, cfg: VisionConfig, base_dir: str | Path = ".", allowed_keys: set[str] | None = None):
        self.cfg = cfg
        self.base_dir = Path(base_dir)
        self.allowed_keys = allowed_keys
        self.error: str | None = None
        self.model = None
        self._names: dict[int, str] = {}
        model_path = self.base_dir / cfg.yolo_model
        if not model_path.exists():
            self.error = f"YOLO model not found: {model_path}"
            return
        try:
            from ultralytics import YOLO  # type: ignore

            self.model = YOLO(str(model_path))
            names = getattr(self.model, "names", {}) or {}
            if isinstance(names, (list, tuple)):
                self._names = {i: str(name) for i, name in enumerate(names)}
            else:
                self._names = {int(k): str(v) for k, v in dict(names).items()}
        except Exception as exc:  # pragma: no cover - optional dependency
            self.error = f"Could not load YOLO model: {exc}"
            self.model = None

    @property
    def available(self) -> bool:
        return self.model is not None

    @property
    def keys(self) -> set[str]:
        return set(self._names.values())

    def detect(self, frame: np.ndarray, roi: list[float] | None = None) -> list[TokenDetection]:
        if self.model is None or frame is None or frame.size == 0:
            return []
        h, w = frame.shape[:2]
        x1, y1, x2, y2 = resolve_roi(roi or self.cfg.token_roi, w, h)
        crop = frame[y1:y2, x1:x2]
        try:
            results = self.model.predict(crop, conf=float(self.cfg.yolo_confidence), verbose=False)
        except Exception as exc:  # pragma: no cover
            self.error = f"YOLO inference failed: {exc}"
            return []
        out: list[TokenDetection] = []
        for result in results:
            boxes = getattr(result, "boxes", None)
            if boxes is None:
                continue
            for box in boxes:
                cls_id = int(box.cls[0]) if getattr(box, "cls", None) is not None else -1
                raw_name = self._names.get(cls_id, "")
                key = token_key_for_template(raw_name)
                if key is None:
                    key = "".join(ch for ch in raw_name.lower() if ch.isalnum()).replace(" ", "_")
                if self.allowed_keys is not None and key not in self.allowed_keys:
                    continue
                conf = float(box.conf[0]) if getattr(box, "conf", None) is not None else 0.0
                coords = box.xyxy[0].tolist()
                bx1, by1, bx2, by2 = [int(round(float(v))) for v in coords]
                bx1 = max(0, bx1)
                by1 = max(0, by1)
                bw, bh = max(1, bx2 - bx1), max(1, by2 - by1)
                out.append(TokenDetection(key=key, confidence=conf, x=x1 + bx1, y=y1 + by1, w=bw, h=bh))
                if len(out) >= self.cfg.max_detections:
                    return out
        return out

    def describe(self) -> str:
        if self.model is None:
            return f"YOLO detector unavailable: {self.error}"
        return f"YOLO detector loaded ({len(self._names)} classes): {self.cfg.yolo_model}"
