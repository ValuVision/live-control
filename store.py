"""Trwały stan aplikacji w pliku JSON (stan.json)."""
import json
import os
import threading

DEFAULT = {
    "active_channel": None,
    "channels": {},          # channel_id -> {"title":..., "stream_id":...}
    "items": [],             # zatwierdzona agenda
    "approved_at": None,
    "draft": None,           # pobrana, jeszcze niezatwierdzona agenda
    "agenda_source": None,   # wykryte źródło danych agendy (JSON)
    "settings": {},
}


class Store:
    def __init__(self, path):
        self.path = path
        self.lock = threading.RLock()
        self.data = self._load()

    def _load(self):
        data = json.loads(json.dumps(DEFAULT))
        if os.path.exists(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    data.update(json.load(f))
            except Exception:
                os.replace(self.path, self.path + ".uszkodzony")
        return data

    def save(self):
        with self.lock:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)

    def item(self, key):
        for it in self.data["items"]:
            if it["key"] == key:
                return it
        return None
