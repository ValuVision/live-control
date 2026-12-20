"""Aktualizacje z GitHub Releases: sprawdzenie przy starcie, instalacja na żądanie."""
import os
import re
import subprocess
import sys
import tempfile
import threading
import zipfile

import requests

from paths import APP_DIR, FROZEN
from version import ASSET_NAME, UPDATE_REPO, VERSION

STATE = {"checked": False, "available": False, "latest": None, "notes": "", "url": None, "error": None, "applying": False}


def _v(s):
    return tuple(int(x) for x in re.findall(r"\d+", s or "")[:3]) or (0,)


def check():
    STATE["checked"] = False
    if "OWNER/" in UPDATE_REPO:
        STATE.update(checked=True, error="Aktualizacje nie są jeszcze skonfigurowane.")
        return STATE
    try:
        r = requests.get(f"https://api.github.com/repos/{UPDATE_REPO}/releases/latest",
                         headers={"Accept": "application/vnd.github+json"}, timeout=10)
        r.raise_for_status()
        rel = r.json()
        asset = next((a for a in rel.get("assets", []) if a.get("name") == ASSET_NAME), None)
        latest = rel.get("tag_name", "").lstrip("v")
        STATE.update(checked=True, error=None, latest=latest, notes=(rel.get("body") or "")[:2000],
                     url=asset["browser_download_url"] if asset else None,
                     available=bool(asset) and _v(latest) > _v(VERSION))
    except Exception as e:
        STATE.update(checked=True, available=False, error=f"Nie udało się sprawdzić aktualizacji: {e}")
    return STATE


def check_async():
    threading.Thread(target=check, daemon=True).start()


def apply(port):
    """Pobiera nową wersję, a skrypt pomocniczy podmienia pliki po zamknięciu programu i uruchamia go ponownie."""
    if not FROZEN or os.name != "nt":
        raise RuntimeError("Automatyczna aktualizacja działa tylko w wersji .exe na Windows.")
    if not STATE.get("url"):
        raise RuntimeError("Brak nowej wersji do pobrania.")
    STATE["applying"] = True
    work = os.path.join(tempfile.gettempdir(), "LiveControl_update")
    os.makedirs(work, exist_ok=True)
    pkg = os.path.join(work, "pakiet.zip")
    with requests.get(STATE["url"], stream=True, timeout=60) as r:
        r.raise_for_status()
        with open(pkg, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    new = os.path.join(work, "nowa")
    if os.path.isdir(new):
        subprocess.run(["cmd", "/c", "rmdir", "/s", "/q", new], check=False)
    with zipfile.ZipFile(pkg) as z:
        z.extractall(new)
    src = new
    for root, dirs, files in os.walk(new):
        if "LiveControl.exe" in files:
            src = root
            break
    else:
        raise RuntimeError("Pobrany pakiet nie zawiera LiveControl.exe.")
    exe = os.path.join(APP_DIR, "LiveControl.exe")
    bat = os.path.join(work, "aktualizuj.bat")
    with open(bat, "w", encoding="utf-8") as f:
        f.write(f"""@echo off
chcp 65001 >nul
title Aktualizacja Live Control
echo Aktualizuje Live Control... nie zamykaj tego okna.
:czekaj
tasklist /FI "PID eq {os.getpid()}" 2>nul | find "{os.getpid()}" >nul && (timeout /t 1 /nobreak >nul & goto czekaj)
robocopy "{src}" "{APP_DIR}" /E /IS /IT /R:5 /W:1 /NFL /NDL /NJH /NJS >nul
if %ERRORLEVEL% GEQ 8 (
  echo Nie udalo sie podmienic plikow. Sprobuj uruchomic aktualizacje ponownie.
  pause
)
start "" "{exe}" --no-browser --port {port}
exit
""")
    subprocess.Popen(["cmd", "/c", bat], creationflags=0x00000010 | 0x00000200, close_fds=True)  # nowa konsola, osobna grupa
    threading.Timer(1.0, lambda: os._exit(0)).start()
