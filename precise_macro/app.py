"""Entry point for the packaged PreciseMacro.exe.

Double-click (no arguments): opens the HUD with config.yaml next to the exe.
With arguments: runs the normal command line, for example ``PreciseMacro.exe demo``
or ``PreciseMacro.exe run --real``. Output goes to the terminal you started it from.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

BUNDLED_FILES = ("config.yaml", "templates/README.md")


def _bundle_dir() -> Path:
    """Folder with files packed inside the exe (one-file mode unpacks to _MEIPASS)."""
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))


def _app_dir() -> Path:
    """Folder that holds config.yaml, templates and logs."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _prepare_files(app_dir: Path, bundle_dir: Path) -> None:
    """Create missing folders and copy the default config next to the exe on first run."""
    for sub in ("templates/tokens", "templates/buffs", "logs"):
        (app_dir / sub).mkdir(parents=True, exist_ok=True)
    for rel in BUNDLED_FILES:
        dst = app_dir / rel
        src = bundle_dir / rel
        if dst.exists() or not src.exists():
            continue
        try:
            if src.resolve() == dst.resolve():
                continue
        except OSError:
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)


def _attach_console() -> None:
    """Windowed exe: connect to the parent terminal so CLI text is visible."""
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return
    try:
        import ctypes

        if not ctypes.windll.kernel32.AttachConsole(-1):
            return
        sys.stdout = open("CONOUT$", "w", encoding="utf-8", errors="replace")
        sys.stderr = open("CONOUT$", "w", encoding="utf-8", errors="replace")
        sys.stdin = open("CONIN$", "r", encoding="utf-8", errors="replace")
    except Exception:
        pass


def _show_error(text: str) -> None:
    try:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("Precise-Macro", text)
        root.destroy()
        return
    except Exception:
        pass
    try:
        print(text, file=sys.stderr)
    except Exception:
        pass


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    frozen = bool(getattr(sys, "frozen", False))
    app_dir = _app_dir()
    if frozen or not (app_dir / "config.yaml").exists():
        _prepare_files(app_dir, _bundle_dir())

    if not argv:
        os.chdir(app_dir)
        try:
            from precise_macro.gui import launch_gui

            launch_gui(str(app_dir / "config.yaml"))
        except Exception as exc:
            _show_error(f"Precise-Macro could not open the HUD:\n{exc}")
            return 1
        return 0

    if frozen:
        _attach_console()
        os.chdir(app_dir)
    from precise_macro.cli import main as cli_main

    return cli_main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
