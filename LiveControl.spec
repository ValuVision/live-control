# -*- mode: python ; coding: utf-8 -*-
# Budowanie:  pyinstaller LiveControl.spec --noconfirm   → dist/LiveControl/LiveControl.exe
from PyInstaller.utils.hooks import collect_all

datas = [("static", "static")]
binaries, hiddenimports = [], []
for pkg in ("playwright", "googleapiclient", "tzdata", "httplib2", "certifi"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

a = Analysis(["app.py"], pathex=[], datas=datas, binaries=binaries, hiddenimports=hiddenimports,
             excludes=["tkinter", "matplotlib", "numpy"], noarchive=False)
# z ~500 opisów API Google potrzebny jest tylko YouTube (oszczędza ~110 MB)
a.datas = [d for d in a.datas if "discovery_cache/documents" not in d[0].replace("\\", "/") or d[0].endswith("youtube.v3.json")]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="LiveControl", console=True,
          icon="ikona.ico" if __import__("os").path.exists("ikona.ico") else None)
coll = COLLECT(exe, a.binaries, a.datas, name="LiveControl")
