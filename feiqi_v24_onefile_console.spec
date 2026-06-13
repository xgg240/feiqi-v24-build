# -*- mode: python ; coding: utf-8 -*-
a = Analysis(
    ['C:\\feiqi_restored\\main.py'],
    pathex=['C:\\feiqi_restored'],
    binaries=[],
    datas=[('C:\\feiqi_restored\\proxy\\addon_script.py', 'proxy')],
    hiddenimports=[],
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
    a.binaries,
    a.datas,
    [],
    name='feiqi_console',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=True,  # console mode
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
