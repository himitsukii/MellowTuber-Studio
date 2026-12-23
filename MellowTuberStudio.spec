# -*- mode: python ; coding: utf-8 -*-
# PyInstaller onedir build for MellowTuber Studio.
#
# Resulting layout (dist/MellowTuberStudio):
#   MellowTuberStudio.exe           executable
#   resources/icon.ico              application icon (window/taskbar)
#   resources/Quicksand/static/*.ttf bundled UI fonts
#   resources/starter/example/      bundled starter character template
#   _internal/                      Python runtime, PySide6, numpy, sounddevice, DLLs
#
# User data is NOT stored here: settings.json and images/ live in
# %APPDATA%\MellowTuber Studio (see main.py).
import shutil
from pathlib import Path
from PyInstaller.utils.hooks import collect_all

SPEC_DIR = Path(SPECPATH)
datas = [
    (str(SPEC_DIR / 'Quicksand' / 'static' / '*.ttf'), 'resources/Quicksand/static'),
    (str(SPEC_DIR / 'icon.ico'), 'resources'),
]
# Starter character templates: every project-root folder with a profile.json
# (e.g. example/) is bundled as resources/starter/<folder>/ and installed
# into %APPDATA%\MellowTuber Studio on a fresh first launch.
for _tpl in sorted(SPEC_DIR.iterdir()):
    if _tpl.is_dir() and (_tpl / 'profile.json').is_file():
        for _file in sorted(_tpl.iterdir()):
            if _file.is_file():
                datas.append((str(_file), f'resources/starter/{_tpl.name}'))
binaries = []
hiddenimports = []
tmp_ret = collect_all('sounddevice')
datas += tmp_ret[0]
binaries += tmp_ret[1]
hiddenimports += tmp_ret[2]


a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='MellowTuberStudio',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=[str(SPEC_DIR / 'icon.ico')],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='MellowTuberStudio',
)

# PyInstaller 6 collects datas into _internal/ by default. Mirror the app
# resources next to the exe (resources/) as well, so the installed layout has
# a clear, stable resources folder; _internal/resources stays as a fallback.
_src_resources = Path(DISTPATH) / 'MellowTuberStudio' / '_internal' / 'resources'
_dst_resources = Path(DISTPATH) / 'MellowTuberStudio' / 'resources'
if _src_resources.is_dir():
    shutil.copytree(_src_resources, _dst_resources, dirs_exist_ok=True)
