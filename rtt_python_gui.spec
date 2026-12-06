# -*- mode: python ; coding: utf-8 -*-

a = Analysis(
    ['qt_rtt_gui.py'],
    datas=[('debug/demo_log.txt', 'debug')],
    hiddenimports=[],
    excludes=[
        'PyQt5', 'PyQt6', 'PySide2',
        'matplotlib', 'tkinter', 'FreeSimpleGUI',
        'PySide6WebEngineCore', 'PySide6WebEngineWidgets',
        'PySide6Pdf', 'PySide6PdfWidgets',
    ],
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    name='rtt_python_gui',
    strip=True,
    upx=True,
    console=False,
)
