# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for a single-file PreciseMacro.exe (Windows).

Build on Windows:
    python -m pip install -r requirements.txt pyinstaller
    python -m PyInstaller --noconfirm --clean PreciseMacro.spec
The exe appears in dist\PreciseMacro.exe.
"""

import sys
from pathlib import Path

project_root = Path(SPECPATH)

hiddenimports = [
    "tkinter",
    "tkinter.ttk",
    "tkinter.messagebox",
]
if sys.platform == "win32":
    hiddenimports += [
        "pydirectinput",
        "pynput",
        "pynput.keyboard",
        "pynput._util",
        "pynput._util.win32",
    ]

a = Analysis(
    ["precise_macro/app.py"],
    pathex=[str(project_root)],
    binaries=[],
    datas=[
        ("config.yaml", "."),
        ("templates/README.md", "templates"),
    ],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "pytest",
        "ultralytics",
        "torch",
        "matplotlib",
        "pandas",
        "scipy",
        "PIL",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="PreciseMacro",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
