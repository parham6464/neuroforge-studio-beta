# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec: onedir Studio backend + unmodified NeuroForge engine.

Onedir keeps the 700+ MB payload on disk instead of extracting it into a temp folder on every
launch, which is what made cold start take about a minute.
"""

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
    # NCE/voice: bundled offline faster-whisper (record-then-transcribe)
    "numpy",
    "faster_whisper",
    "ctranslate2",
    "onnxruntime",
    "av",
    "tokenizers",
    "huggingface_hub",
    "fsspec",
    "tqdm",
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
# NeuroForge v2 is an ICM workspace: bundle its Markdown maps/playbooks/templates as engine data.
WORKSPACE_NAMES = ["AGENTS.md", "MAP.md", "CONTEXT.md", "README.md", "VERSION"]
WORKSPACE_DIRS = sorted([p.name for p in SOURCE.iterdir() if p.is_dir() and len(p.name) > 3 and p.name[:2].isdigit() and p.name[2] == "_"]) + ["_templates", "_tools"]
for name in WORKSPACE_NAMES:
    candidate = SOURCE / name
    if candidate.is_file():
        datas.append((str(candidate), "neuroforge/workspace"))
for folder in WORKSPACE_DIRS:
    base = SOURCE / folder
    if base.is_dir():
        for path in sorted(base.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts and path.suffix not in {".pyc", ".pyo"}:
                dest = (Path("neuroforge/workspace") / path.parent.relative_to(SOURCE)).as_posix()
                datas.append((str(path), dest))

# Bundled faster-whisper models (staged by scripts/build_runtime.ps1; never referenced from an external path at runtime)
for model_name in ("base", "small"):
    model_src = ROOT / "runtime" / "models" / f"faster-whisper-{model_name}"
    if model_src.is_dir() and (model_src / "model.bin").is_file():
        for path in sorted(model_src.rglob("*")):
            if path.is_file():
                datas.append((str(path), (Path(f"models/faster-whisper-{model_name}") / path.parent.relative_to(model_src)).as_posix()))
        print(f"[runtime.spec] bundled faster-whisper-{model_name}: {model_src}")
    else:
        print(f"[runtime.spec] WARNING: faster-whisper-{model_name} not staged at {model_src}")

hiddenimports += collect_submodules("studio_backend")
hiddenimports = sorted(set(hiddenimports))

# Bundle a modern MSVC++ runtime (14.4x from System32) next to the exe inside _MEIPASS.
# ctranslate2 (faster-whisper) needs a current MSVCP140; some machines have an old copy earlier on PATH
# (e.g. a JDK 11 bin folder with 14.16), which caused an access violation on model load.
_sys32 = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
for _dll_name in ("msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "msvcp140_atomic_wait.dll", "msvcp140_codecvt_ids.dll", "vcruntime140.dll", "vcruntime140_1.dll", "concrt140.dll"):
    _dll_path = _sys32 / _dll_name
    if _dll_path.is_file():
        binaries.append((str(_dll_path), "."))
        print(f"[runtime.spec] bundled VC++ runtime: {_dll_name} ({_dll_path.stat().st_size // 1024} KB)")
    else:
        print(f"[runtime.spec] WARNING: VC++ runtime not found in System32: {_dll_name}")

a = Analysis(
    [str(ROOT / "packaging" / "runtime_entry.py")],
    pathex=[str(ROOT / "backend"), str(SOURCE / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "pandas", "playwright", "tree_sitter", "pytest", "IPython"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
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
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="neuroforge-studio-runtime",
)
