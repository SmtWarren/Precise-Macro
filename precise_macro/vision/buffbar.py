"""Buff-bar icon reader with optional Tesseract stack OCR."""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from ..catalog import BUFFS, buff_key_for_template
from ..config import BuffBarConfig
from ..models import BuffObservation


@dataclass
class _BuffTemplate:
    key: str
    image: np.ndarray
    mask3: np.ndarray | None
    width: int
    height: int


class BuffBarReader:
    """Read active buffs from fixed-size icon slots along the top-left buff bar.

    Strategy:
      * one template per buff in templates/buffs/<buff>.png
      * each template is resized to ``icon_size`` and cropped by ``inset`` so the
        bottom stack number and emptying background do not dominate the match
      * a small ``search_px`` margin tolerates icon jitter
      * if ``ocr`` is true, Tesseract reads the stack number from the bottom of the icon
        (pytesseract and the Tesseract binary are optional).
    """

    def __init__(self, cfg: BuffBarConfig, base_dir: str | Path = ".", templates_dir: str | Path | None = None):
        self.cfg = cfg
        self.base_dir = Path(base_dir)
        if templates_dir is None:
            self.templates_dir = self.base_dir / "templates" / "buffs"
        else:
            root = Path(templates_dir)
            if not root.is_absolute():
                root = self.base_dir / root
            self.templates_dir = root / "buffs"
        self.templates: list[_BuffTemplate] = []
        self.skipped: list[str] = []
        self.ocr_ready = False
        self._ocr = None
        if cfg.enabled:
            self._load()
            if cfg.ocr:
                self._init_ocr()

    def _init_ocr(self) -> None:
        if shutil.which("tesseract") is None:
            return
        try:
            import pytesseract  # type: ignore

            self._ocr = pytesseract
            self.ocr_ready = True
        except Exception:
            self.ocr_ready = False

    @property
    def available_keys(self) -> set[str]:
        return {t.key for t in self.templates}

    @property
    def available(self) -> bool:
        return bool(self.templates) and self.cfg.enabled

    def _load(self) -> None:
        if not self.templates_dir.exists():
            return
        size = int(self.cfg.icon_size)
        ix1, iy1, ix2, iy2 = self.cfg.inset
        for path in sorted(self.templates_dir.iterdir()):
            if path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".bmp", ".webp"):
                continue
            key = buff_key_for_template(path.stem)
            if key is None:
                stem_norm = path.stem.lower().strip().replace(" ", "_").replace("-", "_")
                if stem_norm not in BUFFS:
                    self.skipped.append(path.name)
                    continue
                key = stem_norm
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
            bgr = cv2.resize(bgr, (size, size), interpolation=cv2.INTER_AREA)
            if alpha is not None:
                alpha = cv2.resize(alpha, (size, size), interpolation=cv2.INTER_AREA)
            cx1 = max(0, min(size - 1, int(round(ix1 * size))))
            cy1 = max(0, min(size - 1, int(round(iy1 * size))))
            cx2 = max(cx1 + 1, min(size, int(round(ix2 * size))))
            cy2 = max(cy1 + 1, min(size, int(round(iy2 * size))))
            crop = np.ascontiguousarray(bgr[cy1:cy2, cx1:cx2])
            mask3 = None
            if alpha is not None:
                acrop = alpha[cy1:cy2, cx1:cx2]
                binary = (acrop >= 0.2).astype(np.uint8) * 255
                if int(binary.sum()) > 0:
                    mask3 = cv2.merge([binary, binary, binary])
            self.templates.append(_BuffTemplate(key, crop, mask3, crop.shape[1], crop.shape[0]))

    def _match_template(self, patch: np.ndarray, tpl: _BuffTemplate) -> tuple[float, tuple[int, int]]:
        if tpl.width > patch.shape[1] or tpl.height > patch.shape[0]:
            return -1.0, (0, 0)
        try:
            if tpl.mask3 is not None:
                res = cv2.matchTemplate(patch, tpl.image, cv2.TM_SQDIFF_NORMED, mask=tpl.mask3)
                min_val, _max_val, min_loc, _max_loc = cv2.minMaxLoc(res)
                return 1.0 - float(min_val), min_loc
            res = cv2.matchTemplate(patch, tpl.image, cv2.TM_CCOEFF_NORMED)
            _min_val, max_val, _min_loc, max_loc = cv2.minMaxLoc(res)
            return float(max_val), max_loc
        except cv2.error:
            return -1.0, (0, 0)

    def _read_stack(self, slot: np.ndarray, key: str) -> int | None:
        if not self.ocr_ready or self._ocr is None:
            return None
        size = slot.shape[0]
        crop = slot[int(size * 0.52): size, 0:size]
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        gray = cv2.resize(gray, None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)
        # Stack text is white with a dark outline. Keep near-white pixels.
        _thr, binary = cv2.threshold(gray, 170, 255, cv2.THRESH_BINARY_INV)
        binary = cv2.copyMakeBorder(binary, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255)
        try:
            text = self._ocr.image_to_string(
                binary,
                config="--psm 7 -c tessedit_char_whitelist=xX0123456789.",
            )
        except Exception:
            return None
        match = re.search(r"[xX]?\s*(\d{1,2})", text or "")
        if not match:
            return None
        value = int(match.group(1))
        cap = self.cfg.max_stack_hint.get(key, BUFFS[key].max_stacks if key in BUFFS else 100)
        if 1 <= value <= max(1, cap):
            return value
        return None

    def read(self, frame: np.ndarray) -> tuple[dict[str, BuffObservation], set[str]]:
        """Return (active buff observations, keys that have templates)."""
        available = self.available_keys
        if not self.templates or frame is None or frame.size == 0:
            return {}, set()
        h, w = frame.shape[:2]
        cfg = self.cfg
        size = int(cfg.icon_size)
        search = int(cfg.search_px)
        x0_bar = int(cfg.x)
        y0_bar = int(cfg.y)
        empty_streak = 0
        found: dict[str, BuffObservation] = {}

        for slot in range(max(1, int(cfg.max_icons))):
            x0 = x0_bar + slot * size
            y0 = y0_bar
            if x0 >= w or y0 >= h:
                break
            full_x1, full_y1 = max(0, x0), max(0, y0)
            full_x2, full_y2 = min(w, x0 + size), min(h, y0 + size)
            if full_x2 - full_x1 < max(4, size // 2) or full_y2 - full_y1 < max(4, size // 2):
                break
            sx1, sy1 = max(0, x0 - search), max(0, y0 - search)
            sx2, sy2 = min(w, x0 + size + search), min(h, y0 + size + search)
            patch = np.ascontiguousarray(frame[sy1:sy2, sx1:sx2])

            best_key: str | None = None
            best_score = -1.0
            for tpl in self.templates:
                score, _loc = self._match_template(patch, tpl)
                if score > best_score:
                    best_score = score
                    best_key = tpl.key
            if best_key is None or best_score < cfg.threshold:
                empty_streak += 1
                if empty_streak >= 4:
                    break
                continue
            empty_streak = 0
            stacks = None
            if cfg.ocr:
                slot_patch = frame[full_y1:full_y2, full_x1:full_x2]
                if slot_patch.shape[0] == size and slot_patch.shape[1] == size:
                    stacks = self._read_stack(slot_patch, best_key)
            obs = BuffObservation(
                key=best_key,
                active=True,
                stacks=stacks,
                remaining_s=None,
                fill=None,
                confidence=float(min(1.0, max(0.0, best_score))),
            )
            prev = found.get(best_key)
            if prev is None or (obs.stacks or 0) > (prev.stacks or 0) or obs.confidence > prev.confidence:
                found[best_key] = obs
        return found, available

    def describe(self) -> str:
        if not self.cfg.enabled:
            return "Buff bar reader disabled"
        if not self.templates:
            return f"No buff templates loaded from {self.templates_dir}"
        msg = f"{len(self.templates)} buff templates: {', '.join(sorted(self.available_keys))}"
        if self.skipped:
            msg += f"; skipped {len(self.skipped)} files"
        if self.cfg.ocr and not self.ocr_ready:
            msg += "; OCR requested but pytesseract/Tesseract is unavailable"
        return msg
