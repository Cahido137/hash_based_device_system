# -*- mode: python ; coding: utf-8 -*-
"""One-folder GUI build for HashDeviceSystem."""

import os
import sys

from PyInstaller.utils.hooks import collect_submodules

spec_dir = os.path.dirname(os.path.abspath(SPEC))
repo_root = os.path.dirname(spec_dir)

a = Analysis(
    [os.path.join(spec_dir, 'run_gui.py')],
    pathex=[repo_root],
    binaries=[],
    datas=[(os.path.join(repo_root, 'device_system', 'assets', 'njupt-header.png'), 'device_system/assets')],
    hiddenimports=collect_submodules('device_system'),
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
    name='HashDeviceSystem',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='HashDeviceSystem',
)

if sys.platform == 'darwin':
    app = BUNDLE(
        coll,
        name='HashDeviceSystem.app',
        bundle_identifier='io.github.cahido137.hashdevicesystem',
        version=os.environ.get('APP_VERSION', '0.0.0'),
    )
