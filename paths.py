"""Ścieżki: program (podmieniany przy aktualizacji) osobno, dane użytkownika osobno."""
import os
import shutil
import sys

FROZEN = getattr(sys, "frozen", False)
APP_DIR = os.path.dirname(sys.executable) if FROZEN else os.path.dirname(os.path.abspath(__file__))
RES_DIR = getattr(sys, "_MEIPASS", APP_DIR)          # pliki wbudowane (static/)

if os.environ.get("LC_DATA"):
    DATA_DIR = os.environ["LC_DATA"]
elif FROZEN:
    DATA_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "LiveControl")
else:
    DATA_DIR = APP_DIR

if FROZEN:
    docs = os.path.join(os.path.expanduser("~"), "Documents")
    GRAPHICS_DEFAULT = os.path.join(docs if os.path.isdir(docs) else DATA_DIR, "Live Control", "grafiki")
else:
    GRAPHICS_DEFAULT = os.path.join(APP_DIR, "grafiki")

os.makedirs(DATA_DIR, exist_ok=True)


def migrate_old_data():
    """Pierwsze uruchomienie wersji .exe: przenosi stan, logowania i client_secret ze starej wersji (skrypt .bat)."""
    if not FROZEN or os.path.exists(os.path.join(DATA_DIR, "stan.json")):
        return None
    home = os.path.expanduser("~")
    cands = [APP_DIR, os.path.dirname(APP_DIR), r"C:\LiveControl", r"C:\LiveControl\LiveControl"]
    for base in (os.path.join(home, "Desktop"), os.path.join(home, "Downloads"), os.path.join(home, "Documents")):
        cands += [os.path.join(base, "LiveControl"), os.path.join(base, "LiveControl", "LiveControl")]
    for c in cands:
        if os.path.exists(os.path.join(c, "stan.json")) or os.path.exists(os.path.join(c, "client_secret.json")):
            for f in ("stan.json", "client_secret.json", "agenda_surowe.json"):
                src = os.path.join(c, f)
                if os.path.exists(src) and not os.path.exists(os.path.join(DATA_DIR, f)):
                    shutil.copy2(src, os.path.join(DATA_DIR, f))
            if os.path.isdir(os.path.join(c, "konta")):
                shutil.copytree(os.path.join(c, "konta"), os.path.join(DATA_DIR, "konta"), dirs_exist_ok=True)
            if os.path.isdir(os.path.join(c, "grafiki")) and os.listdir(os.path.join(c, "grafiki")):
                shutil.copytree(os.path.join(c, "grafiki"), GRAPHICS_DEFAULT, dirs_exist_ok=True)
            return c
    return None
