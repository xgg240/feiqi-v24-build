# -*- mode: python ; coding: utf-8 -*-
# 飞行棋v24 - ONE FILE 模式 (PyInstaller 6+)
# 一个 exe 全部内嵌, Win 用户双击即用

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
    name='飞行棋v24_onefile',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    console=False,  # GUI 模式, no console
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='C:\\feiqi_restored\\build\\feiqi_v24_winx64\\feiqi_v24_winx64.exe',  # 复用图标
)
