# -*- mode: python ; coding: utf-8 -*-

import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules


customtkinter_data = collect_data_files("customtkinter")
yt_dlp_data, yt_dlp_binaries, yt_dlp_hidden = collect_all("yt_dlp")
ejs_data, ejs_binaries, ejs_hidden = collect_all("yt_dlp_ejs")
notices_root = Path(os.environ["MEDIAVAULT_NOTICES"])
if not (notices_root / "Python-LICENSE.txt").is_file():
    raise SystemExit("Run build.ps1 to prepare the third-party licenses.")
notices = [
    (str(file), str(Path("third-party-licenses") / file.parent.relative_to(notices_root)))
    for file in notices_root.rglob("*") if file.is_file()
]

analysis = Analysis(
    ["app.py"],
    pathex=[],
    binaries=yt_dlp_binaries + ejs_binaries,
    datas=customtkinter_data + yt_dlp_data + ejs_data + notices + [
        ("assets/MediaVault.ico", "assets"),
        ("assets/mediavault-mark.png", "assets"),
        ("assets/mediavault-mascot.png", "assets"),
        ("assets/veyr-visit-sprites.webp", "assets"),
        ("THIRD_PARTY_NOTICES.md", "."),
        ("LICENSE", "."),
    ],
    hiddenimports=(
        collect_submodules("yt_dlp.extractor")
        + collect_submodules("yt_dlp.postprocessor")
        + yt_dlp_hidden
        + ejs_hidden
    ),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["mutagen"],
    noarchive=False,
    optimize=1,
)

pyz = PYZ(analysis.pure)

exe = EXE(
    pyz,
    analysis.scripts,
    analysis.binaries,
    analysis.datas,
    [],
    name="MediaVault",
    icon="assets/MediaVault.ico",
    version="windows-version.txt",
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
