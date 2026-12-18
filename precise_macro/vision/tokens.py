"""OpenCV template-matching token detector."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from ..catalog import token_key_for_template
from ..config import VisionConfig
from ..models import TokenDetection
from .capture import resolve_roi


@dataclass
class _Template:
    key: str
    source: Path
    image: np.ndarray  # BGR
    alpha: np.ndarray | None  # float32 0..1 or None


@dataclass
class _ScaledTemplate:
    key: str
    image: np.ndarray
    mask3: np.ndarray | None
    width: int
    height: int
    scale: float


class TemplateTokenDetector:
    """Find token sprites from PNG templates in templates/tokens/.

    File stem = token key (for example ``red_boost.png``, ``target_practice.png``,
    ``precise_mark.png``, ``bear_morph.png``). PNG alpha is used as a mask so the
    field background does not affect matching. Use 1-2 template sizes; ``scales``
    covers small UI-size differences.
    """

    def __init__(self, cfg: VisionConfig, base_dir: str | Path = ".", allowed_keys: set[str] | None = None):
        self.cfg = cfg
        self.base_dir = Path(base_dir)
        self.templates_dir = self.base_dir / cfg.templates_dir / "tokens"
        self.templates: list[_Template] = []
        self.skipped: list[str] = []
        self.loaded_files: list[Path] = []
        self._scaled: list[_ScaledTemplate] = []
        self._load(allowed_keys)
        self._prepare()

    @property
    def available(self) -> bool:
        return bool(self._scaled)

    @property
    def keys(self) -> set[str]:
        return {t.key for t in self.templates}

    def _load(self, allowed_keys: set[str] | None) -> None:
        if not self.templates_dir.exists():
            return
        files = sorted(
            p for p in self.templates_dir.iterdir()
            if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".bmp", ".webp")
        )
        for path in files[: self.cfg.max_templates]:
            key = token_key_for_template(path.stem)
            if key is None:
                # Allow custom catalog keys added later by using the stem itself if it
                # already follows the catalog naming style.
                stem_norm = path.stem.lower().strip().replace(" ", "_").replace("-", "_")
                key = stem_norm
            if allowed_keys is not None and key not in allowed_keys:
                self.skipped.append(path.name)
                continue
            img = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
            if img is None:
                self.skipped.append(path.name)
                continue
            alpha: np.ndarray | None = None
            if img.ndim == 2:
                bgr = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
            elif img.shape[2] == 4:
                bgr = img[:, :, :3].copy()
                a = img[:, :, 3].astype(np.float32) / 255.0
                if float(a.min()) < 0.98 and float(a.mean()) > 0.01:
                    alpha = a
            else:
                bgr = img[:, :, :3].copy()
            if bgr.shape[0] < 8 or bgr.shape[1] < 8:
                self.skipped.append(path.name)
                continue
            self.templates.append(_Template(key=key, source=path, image=bgr, alpha=alpha))
            self.loaded_files.append(path)

    def _prepare(self) -> None:
        ds = float(self.cfg.downscale)
        for tpl in self.templates:
            h0, w0 = tpl.image.shape[:2]
            for scale in self.cfg.scales:
                tw = max(8, int(round(w0 * float(scale) * ds)))
                th = max(8, int(round(h0 * float(scale) * ds)))
                interp = cv2.INTER_AREA if scale * ds < 1.0 else cv2.INTER_LINEAR
                img = cv2.resize(tpl.image, (tw, th), interpolation=interp)
                mask3 = None
                if tpl.alpha is not None:
                    a = cv2.resize(tpl.alpha, (tw, th), interpolation=cv2.INTER_AREA)
                    binary = (a >= self.cfg.alpha_threshold / 255.0).astype(np.uint8) * 255
                    if int(binary.sum()) > 0:
                        mask3 = cv2.merge([binary, binary, binary])
                self._scaled.append(_ScaledTemplate(tpl.key, img, mask3, tw, th, float(scale)))
        self._scaled.sort(key=lambda t: t.width * t.height, reverse=True)

    @staticmethod
    def _iou(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
        ax1, ay1, ax2, ay2 = a
        bx1, by1, bx2, by2 = b
        ix1, iy1 = max(ax1, bx1), max(ay1, by1)
        ix2, iy2 = min(ax2, bx2), min(ay2, by2)
        iw, ih = max(0, ix2 - ix1), max(0, iy2 - iy1)
        inter = iw * ih
        if inter <= 0:
            return 0.0
        area_a = max(1, (ax2 - ax1) * (ay2 - ay1))
        area_b = max(1, (bx2 - bx1) * (by2 - by1))
        return inter / float(area_a + area_b - inter)

    def detect(self, frame: np.ndarray, roi: list[float] | None = None) -> list[TokenDetection]:
        if not self._scaled or frame is None or frame.size == 0:
            return []
        h, w = frame.shape[:2]
        x1, y1, x2, y2 = resolve_roi(roi or self.cfg.token_roi, w, h)
        crop = frame[y1:y2, x1:x2]
        ds = float(self.cfg.downscale)
        if ds < 0.999:
            nw = max(1, int(round(crop.shape[1] * ds)))
            nh = max(1, int(round(crop.shape[0] * ds)))
            work = cv2.resize(crop, (nw, nh), interpolation=cv2.INTER_AREA)
        else:
            work = crop
        ch, cw = work.shape[:2]
        candidates: list[TokenDetection] = []

        kernel = np.ones((5, 5), dtype=np.uint8)
        threshold = float(self.cfg.token_threshold)
        for tpl in self._scaled:
            if tpl.width > cw or tpl.height > ch:
                continue
            try:
                if tpl.mask3 is not None:
                    result = cv2.matchTemplate(work, tpl.image, cv2.TM_SQDIFF_NORMED, mask=tpl.mask3)
                    scores = 1.0 - result
                else:
                    scores = cv2.matchTemplate(work, tpl.image, cv2.TM_CCOEFF_NORMED)
                # A field can hold many tokens with the same icon. Keep every local peak
                # above the threshold, not only the single best match per template/scale.
                local_max = (scores >= cv2.dilate(scores, kernel)) & (scores >= threshold)
                ys, xs = np.where(local_max)
                if len(xs) == 0:
                    continue
                order = np.argsort(scores[ys, xs])[::-1][:400]
                for idx in order:
                    lx, ly = int(xs[idx]), int(ys[idx])
                    score = float(scores[ly, lx])
                    fw = max(1, int(round(tpl.width / ds)))
                    fh = max(1, int(round(tpl.height / ds)))
                    candidates.append(
                        TokenDetection(
                            key=tpl.key,
                            confidence=float(min(1.0, max(0.0, score))),
                            x=x1 + int(round(lx / ds)),
                            y=y1 + int(round(ly / ds)),
                            w=fw,
                            h=fh,
                        )
                    )
            except cv2.error:
                continue

        candidates.sort(key=lambda d: d.confidence, reverse=True)
        kept: list[TokenDetection] = []
        for cand in candidates:
            a = (cand.x, cand.y, cand.x + cand.w, cand.y + cand.h)
            duplicate = False
            for other in kept:
                # A pixel box cannot be two different tokens at once. Suppressing across
                # keys also removes low-confidence cross-template matches on the same icon.
                b = (other.x, other.y, other.x + other.w, other.y + other.h)
                if self._iou(a, b) >= self.cfg.nms_iou:
                    duplicate = True
                    break
            if not duplicate:
                kept.append(cand)
            if len(kept) >= self.cfg.max_detections:
                break
        return kept

    def describe(self) -> str:
        if not self.templates:
            return f"No token templates loaded from {self.templates_dir}"
        keys = sorted(self.keys)
        msg = f"{len(self.templates)} token templates ({len(self._scaled)} scaled variants): {', '.join(keys)}"
        if self.skipped:
            msg += f"; skipped {len(self.skipped)} files"
        return msg
