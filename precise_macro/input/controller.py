"""Mouse and keyboard actions. The default backend is a safe dry run."""

from __future__ import annotations

import time

from ..config import Config
from ..models import Action


class InputError(RuntimeError):
    pass


class DryRunController:
    backend = "dry_run"

    def execute(self, action: Action) -> None:
        return None

    def click(self, x: int, y: int, hold_s: float = 0.02) -> None:
        return None

    def press(self, key: str, hold_s: float = 0.04) -> None:
        return None

    def close(self) -> None:
        return None


class PyDirectInputController:
    """Real input for Roblox on Windows. Keep the Roblox window focused."""

    backend = "pydirectinput"

    def __init__(self, cfg: Config):
        try:
            import pydirectinput  # type: ignore

            self._pdi = pydirectinput
        except Exception as exc:  # pragma: no cover - depends on host packages
            raise InputError(
                "pydirectinput is not installed. Run: pip install -r requirements.txt "
                "or keep dry_run: true in config.yaml"
            ) from exc
        self.cfg = cfg
        try:
            self._pdi.FAILSAFE = False
            self._pdi.PAUSE = 0.0
        except Exception:
            pass
        self.backend = "pydirectinput"

    def click(self, x: int, y: int, hold_s: float = 0.02) -> None:
        self._pdi.moveTo(int(x), int(y))
        self._pdi.mouseDown()
        if hold_s > 0:
            time.sleep(hold_s)
        self._pdi.mouseUp()

    def press(self, key: str, hold_s: float = 0.04) -> None:
        if key is None:
            return
        # pydirectinput accepts key names like '1', 'f8', 'space'.
        self._pdi.keyDown(str(key))
        if hold_s > 0:
            time.sleep(hold_s)
        self._pdi.keyUp(str(key))

    def execute(self, action: Action) -> None:
        if action.kind == "click" and action.x is not None and action.y is not None:
            self.click(action.x, action.y, self.cfg.input.click_hold_s)
        elif action.kind == "key" and action.key:
            presses = max(1, int(action.presses))
            gap = max(0.0, float(action.press_gap_s or self.cfg.input.press_gap_s))
            for i in range(presses):
                self.press(action.key, self.cfg.input.key_hold_s)
                if i < presses - 1 and gap > 0:
                    time.sleep(gap)

    def close(self) -> None:
        return None


def make_controller(cfg: Config, dry_run: bool | None = None):
    use_dry = cfg.dry_run if dry_run is None else dry_run
    if use_dry or cfg.input.backend == "dry_run":
        return DryRunController()
    if cfg.input.backend == "pydirectinput":
        return PyDirectInputController(cfg)
    raise InputError(f"Unknown input backend: {cfg.input.backend}")
