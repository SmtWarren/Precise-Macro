"""Optional global hotkeys. Install pynput on Windows (it is in requirements.txt)."""

from __future__ import annotations

from typing import Any

from .config import Config


class HotkeyManager:
    """F8 = resume actions, F9 = hold actions, F10 = stop, F7 = toggle dry run."""

    def __init__(self, runtime: Any, cfg: Config):
        self.runtime = runtime
        self.cfg = cfg
        self._listener: Any = None
        self.error: str | None = None

    def start(self) -> bool:
        try:
            from pynput import keyboard  # type: ignore
        except Exception as exc:
            self.error = f"pynput is not installed; global hotkeys disabled ({exc})"
            return False

        mapping: dict[Any, str] = {}
        for name, action in (
            (self.cfg.input.hotkey_start, "resume"),
            (self.cfg.input.hotkey_pause, "hold"),
            (self.cfg.input.hotkey_stop, "stop"),
            (self.cfg.input.hotkey_toggle_dry_run, "dry_run"),
        ):
            key = getattr(keyboard.Key, str(name).lower().replace("key.", ""), None)
            if key is not None:
                mapping[key] = action
        if not mapping:
            self.error = "No valid hotkeys configured"
            return False

        def on_press(key):
            action = mapping.get(key)
            if action is None:
                return
            try:
                if action == "resume":
                    self.runtime.set_hold(False)
                elif action == "hold":
                    self.runtime.set_hold(True)
                elif action == "stop":
                    self.runtime.request_stop()
                elif action == "dry_run":
                    self.runtime.toggle_dry_run()
            except Exception:
                pass

        self._listener = keyboard.Listener(on_press=on_press)
        self._listener.daemon = True
        self._listener.start()
        return True

    def stop(self) -> None:
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception:
                pass
            self._listener = None
