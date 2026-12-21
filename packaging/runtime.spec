# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec: one-file Studio backend + unmodified NeuroForge engine."""

import os
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH).resolve().parent
SOURCE = Path(os.environ.get("NEUROFORGE_SOURCE", str(ROOT.parent / "neuroforge"))).resolve()

datas = []
binaries = []
hiddenimports = []

PACKAGES = [
    "neuroforge",
    "studio_backend",
    "fastapi",
    "starlette",
    "uvicorn",
    "websockets",
    "wsproto",
    "httpx",
    "httpcore",
    "pydantic",
    "pydantic_core",
    "anyio",
    "h11",
    "click",
    "typer",
    "rich",
    "yaml",
    "multipart",
    "python_multipart",
    "httptools",
    "watchfiles",
    "markdown_it",
    "mdurl",
    "pygments",
    "shellingham",
    # v0.2: voice, mobile relay, connectors and visual generation
    "vosk",
    "edge_tts",
    "aiohttp",
    "aiohappyeyeballs",
    "aiosignal",
    "frozenlist",
    "multidict",
    "yarl",
    "attrs",
    "propcache",
    "paho",
    "certifi",
    "qrcode",
    "paramiko",
    "bcrypt",
    "nacl",
    "cryptography",
    "PIL",
    "pypdf",
]
for package in PACKAGES:
    try:
        package_datas, package_binaries, package_hidden = collect_all(package)
        datas += package_datas
        binaries += package_binaries
        hiddenimports += package_hidden
    except Exception as exc:  # optional package not installed; PyInstaller will report real missing imports
        print(f"[runtime.spec] collect_all skipped {package}: {exc}")

hiddenimports += collect_submodules("neuroforge")
hiddenimports += collect_submodules("studio_backend")
hiddenimports = sorted(set(hiddenimports))

a = Analysis(
    [str(ROOT / "packaging" / "runtime_entry.py")],
    pathex=[str(ROOT / "backend"), str(SOURCE / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "numpy", "pandas", "playwright", "tree_sitter", "pytest", "IPython"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="neuroforge-studio-runtime",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / "packaging" / "resources" / "icon.ico"),
)
