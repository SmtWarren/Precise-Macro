"""Tkinter HUD for Precise-Macro.

The GUI edits nothing in config.yaml. Change the YAML file, then press Start.
"""

from __future__ import annotations

import threading
import time
import webbrowser
from pathlib import Path
from typing import Any

from .config import load_config


class _App:
    def __init__(self, root: Any, config_path: str):
        import tkinter as tk
        from tkinter import ttk

        self.tk = tk
        self.ttk = ttk
        self.root = root
        self.config_path = config_path
        self.runtime: Any = None
        self.thread: threading.Thread | None = None
        self._hud: dict[str, Any] | None = None
        self._result: Any = None
        self._error: str | None = None
        root.title("Precise-Macro | Red Boost HUD")
        root.geometry("760x700")
        root.minsize(680, 620)
        root.configure(bg="#15171c")

        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("TFrame", background="#15171c")
        style.configure("TLabel", background="#15171c", foreground="#e6e8ee", font=("Segoe UI", 10))
        style.configure("Title.TLabel", font=("Segoe UI", 16, "bold"), foreground="#ffdf8a")
        style.configure("Phase.TLabel", font=("Segoe UI", 13, "bold"), foreground="#8fe3ff")
        style.configure("Small.TLabel", font=("Consolas", 9), foreground="#aeb4c2")
        style.configure("TButton", font=("Segoe UI", 10), padding=6)

        top = ttk.Frame(root, padding=12)
        top.pack(fill="x")
        ttk.Label(top, text="PRECISE-MACRO", style="Title.TLabel").pack(side="left")
        self.mode_label = ttk.Label(top, text="idle", style="TLabel")
        self.mode_label.pack(side="right")

        self.phase_label = ttk.Label(root, text="IDLE", style="Phase.TLabel", padding=(14, 2))
        self.phase_label.pack(anchor="w")
        self.status_label = ttk.Label(root, text="Press Start to load config.yaml and begin.", padding=(14, 0))
        self.status_label.pack(anchor="w")

        grid = ttk.Frame(root, padding=(14, 10))
        grid.pack(fill="x")
        self.fields: dict[str, Any] = {}
        labels = [
            ("elapsed", "Session time"),
            ("counters", "Scorch / X-Flame counters"),
            ("xflame", "X-Flame sync"),
            ("scorch", "Scorch timer"),
            ("marks", "Field marks"),
            ("stacks", "Precision / Red Boost / Mark"),
            ("petals", "Pink / Red petals"),
            ("action", "Last action"),
            ("note", "Planner note"),
            ("uptime", "Uptime (Red / Prec / Mark / Heat)"),
        ]
        for i, (key, label) in enumerate(labels):
            ttk.Label(grid, text=label + ":", style="Small.TLabel").grid(row=i, column=0, sticky="nw", padx=(0, 10), pady=2)
            val = ttk.Label(grid, text="-", style="TLabel", wraplength=560, justify="left")
            val.grid(row=i, column=1, sticky="w", pady=2)
            self.fields[key] = val
        grid.columnconfigure(1, weight=1)

        ttk.Label(root, text="Top token priorities", style="Small.TLabel", padding=(14, 6, 14, 0)).pack(anchor="w")
        self.top_text = self.tk.Text(root, height=8, bg="#0f1115", fg="#dfe4ee", font=("Consolas", 9), relief="flat", wrap="word")
        self.top_text.pack(fill="both", expand=True, padx=14, pady=(2, 8))

        buttons = ttk.Frame(root, padding=(14, 4))
        buttons.pack(fill="x")
        self.start_btn = ttk.Button(buttons, text="Start", command=self.start)
        self.start_btn.pack(side="left", padx=(0, 6))
        self.hold_btn = ttk.Button(buttons, text="Hold actions (F9)", command=self.toggle_hold, state="disabled")
        self.hold_btn.pack(side="left", padx=6)
        self.stop_btn = ttk.Button(buttons, text="Stop (F10)", command=self.stop, state="disabled")
        self.stop_btn.pack(side="left", padx=6)
        self.dry_btn = ttk.Button(buttons, text="Toggle dry run (F7)", command=self.toggle_dry, state="disabled")
        self.dry_btn.pack(side="left", padx=6)
        ttk.Button(buttons, text="Open logs", command=self.open_logs).pack(side="right")

        self.paths_label = ttk.Label(root, text="", style="Small.TLabel", padding=(14, 2, 14, 10), wraplength=720, justify="left")
        self.paths_label.pack(anchor="w")
        self.root.after(100, self._poll)

    # ------------------------------------------------------------------ controls
    def start(self) -> None:
        if self.thread is not None and self.thread.is_alive():
            return
        try:
            cfg = load_config(self.config_path)
        except Exception as exc:
            self.status_label.configure(text=f"Config error: {exc}")
            return
        from .engine import MacroRuntime

        try:
            self.runtime = MacroRuntime(cfg, base_dir=".", hook=self._on_hud)
        except Exception as exc:
            self.status_label.configure(text=f"Startup error: {exc}")
            self.runtime = None
            return
        self._result = None
        self._error = None
        self._hud = None
        self.start_btn.configure(state="disabled")
        self.hold_btn.configure(state="normal")
        self.stop_btn.configure(state="normal")
        self.dry_btn.configure(state="normal")
        self.text_delete()
        self.status_label.configure(text=f"Running... templates: {self.runtime.token_detector.describe()}")
        self.thread = threading.Thread(target=self._worker, daemon=True)
        self.thread.start()

    def _worker(self) -> None:
        try:
            self._result = self.runtime.run()
        except Exception as exc:
            self._error = f"{type(exc).__name__}: {exc}"

    def toggle_hold(self) -> None:
        if self.runtime is not None:
            self.runtime.toggle_hold()
            self.hold_btn.configure(text="Resume actions (F8)" if self.runtime.hold_mode else "Hold actions (F9)")

    def stop(self) -> None:
        if self.runtime is not None:
            self.runtime.request_stop()

    def toggle_dry(self) -> None:
        if self.runtime is not None:
            self.runtime.toggle_dry_run()
            self.status_label.configure(text=("DRY RUN (no real input)" if self.runtime.dry_run_active else "REAL INPUT ENABLED"))

    def open_logs(self) -> None:
        if self.runtime is not None:
            folder = Path(self.runtime.logger.log_dir).resolve()
        else:
            folder = (Path("logs")).resolve()
        folder.mkdir(parents=True, exist_ok=True)
        try:
            webbrowser.open(folder.as_uri())
        except Exception:
            pass

    # ------------------------------------------------------------------ UI updates
    def _on_hud(self, hud: dict[str, Any]) -> None:
        self._hud = hud

    def text_delete(self) -> None:
        self.top_text.configure(state="normal")
        self.top_text.delete("1.0", "end")
        self.top_text.configure(state="disabled")

    @staticmethod
    def _fmt_time(seconds: float | None) -> str:
        if seconds is None:
            return "-"
        seconds = max(0, int(seconds))
        return f"{seconds // 60}:{seconds % 60:02d}"

    def _render_hud(self, hud: dict[str, Any]) -> None:
        self.phase_label.configure(text=str(hud.get("phase", "?")).upper())
        self.mode_label.configure(text=("DRY RUN" if hud.get("dry_run") else "REAL INPUT") + (" | HOLD" if hud.get("held_mode") else ""))
        self.fields["elapsed"].configure(text=f"{self._fmt_time(hud.get('elapsed'))} elapsed | {self._fmt_time(hud.get('remaining_boost'))} left")
        self.fields["counters"].configure(text=f"Scorch {hud.get('boost_count')}/29 | X-Flame {hud.get('battle_count')}/24")
        self.fields["xflame"].configure(text=str(hud.get("xflame_status", "-")))
        scorch = "active, " + str(hud.get("scorch_remaining")) + "s left" if hud.get("scorch_remaining") is not None else f"cooldown {hud.get('scorch_cd')}s"
        self.fields["scorch"].configure(text=scorch)
        self.fields["marks"].configure(text=f"{hud.get('field_marks')}/{hud.get('field_marks_target')} active | Precise Mark x{hud.get('precise_mark')}")
        self.fields["stacks"].configure(text=f"x{hud.get('precision')} / x{hud.get('red_boost')} / x{hud.get('precise_mark')}")
        self.fields["petals"].configure(text=f"x{hud.get('pink_petal')} / x{hud.get('red_petal')}")
        action = hud.get("last_action")
        self.fields["action"].configure(text=(action.get("reason") or action.get("kind")) if action else "-")
        self.fields["note"].configure(text=str(hud.get("note", "-")))
        up = hud.get("uptime_pct", {})
        self.fields["uptime"].configure(text=f"{up.get('red_boost', 0)}% / {up.get('precision', 0)}% / {up.get('precise_mark', 0)}% / {up.get('flame_heat', 0)}%")
        lines = []
        for t in hud.get("top_tokens", []):
            tag = "HOLD" if t.get("hold") else "PICK"
            lines.append(f"{tag} {t.get('token'):<17} {t.get('utility'):>7.1f}  {t.get('reason')}")
        upcoming = hud.get("upcoming") or []
        if upcoming:
            lines.append("")
            lines.append("Upcoming: " + " | ".join(str(u) for u in upcoming[:4]))
        self.top_text.configure(state="normal")
        self.top_text.delete("1.0", "end")
        self.top_text.insert("1.0", "\n".join(lines) if lines else "No ranked token yet.")
        self.top_text.configure(state="disabled")
        self.paths_label.configure(text=f"Log: {hud.get('log_human')}")

    def _poll(self) -> None:
        try:
            if self._hud is not None:
                self._render_hud(self._hud)
            if self.thread is not None and not self.thread.is_alive() and self.start_btn.cget("state") == "disabled":
                self.hold_btn.configure(state="disabled", text="Hold actions (F9)")
                self.stop_btn.configure(state="disabled")
                self.dry_btn.configure(state="disabled")
                self.start_btn.configure(state="normal")
                if self._error:
                    self.status_label.configure(text=f"Stopped with error: {self._error}")
                elif self._result is not None:
                    self.phase_label.configure(text="FINISHED")
                    self.status_label.configure(text=f"Finished ({self._result.stop_reason}). {self._result.actions} actions, {self._result.ticks} ticks.")
                    self.paths_label.configure(text=f"Summary: {self._result.summary_path}")
                    self.text_delete()
                    self.top_text.configure(state="normal")
                    s = self._result.summary
                    lines = [f"Elapsed: {s.get('elapsed_s', 0):.1f}s", ""]
                    for key, row in s.get("buffs", {}).items():
                        if row.get("uptime_pct", 0) > 0 or row.get("sessions", 0) > 0:
                            lines.append(f"{key:<18} {row['uptime_pct']:>6.1f}%  avg x{row['avg_stacks_when_active']:.2f}  peak x{row['peak_stacks']}  runs {row['sessions']}")
                    self.top_text.insert("1.0", "\n".join(lines))
                    self.top_text.configure(state="disabled")
                else:
                    self.status_label.configure(text="Stopped.")
        except Exception as exc:
            self.status_label.configure(text=f"UI error: {exc}")
        self.root.after(150, self._poll)


def launch_gui(config_path: str = "config.yaml") -> None:
    try:
        import tkinter as tk
    except Exception as exc:
        raise RuntimeError("Tkinter is not available in this Python build") from exc
    try:
        root = tk.Tk()
    except Exception as exc:
        raise RuntimeError(f"Could not open a window (no display?): {exc}") from exc
    _App(root, config_path)
    root.mainloop()
