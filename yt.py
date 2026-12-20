"""YouTube Live Streaming API: konta (kanały), strumień, transmisje, przejścia.
Klasa Fake* symuluje YouTube w trybie demo."""
import datetime as dt
import io
import json
import os
import random
import threading
import time

SCOPES = ["https://www.googleapis.com/auth/youtube"]
HEALTH_PL = {"good": "Dobra", "ok": "OK", "bad": "Zła", "noData": "Brak danych", None: "Brak danych"}


class YTError(Exception):
    pass


def _err(e):
    try:
        from googleapiclient.errors import HttpError
        if isinstance(e, HttpError):
            d = json.loads(e.content.decode("utf-8"))
            err = d.get("error", {})
            reasons = ", ".join(x.get("reason", "") for x in err.get("errors", []))
            return f"{err.get('message', str(e))} [{reasons}]"
    except Exception:
        pass
    return str(e)


def _norm_stream(s):
    st = s.get("status", {})
    hs = st.get("healthStatus", {}) or {}
    cdn = s.get("cdn", {})
    ing = cdn.get("ingestionInfo", {}) or {}
    return {
        "id": s["id"], "title": s.get("snippet", {}).get("title", ""),
        "status": st.get("streamStatus", "inactive"),
        "health": hs.get("status"), "health_pl": HEALTH_PL.get(hs.get("status"), hs.get("status")),
        "issues": [{"severity": i.get("severity"), "type": i.get("type"), "reason": i.get("reason"),
                    "description": i.get("description")} for i in hs.get("configurationIssues", []) or []],
        "address": ing.get("ingestionAddress", ""), "address_rtmps": ing.get("rtmpsIngestionAddress", ""),
        "key": ing.get("streamName", ""), "resolution": cdn.get("resolution"), "frameRate": cdn.get("frameRate"),
        "reusable": s.get("contentDetails", {}).get("isReusable", False),
    }


def _norm_bc(b):
    cd = b.get("contentDetails", {})
    return {
        "id": b["id"], "title": b.get("snippet", {}).get("title", ""),
        "life": b.get("status", {}).get("lifeCycleStatus"),
        "privacy": b.get("status", {}).get("privacyStatus"),
        "bound_stream": cd.get("boundStreamId"),
        "embed": (cd.get("monitorStream") or {}).get("embedHtml", ""),
        "scheduled": b.get("snippet", {}).get("scheduledStartTime"),
    }


def _clean_title(t):
    return (t or "").replace("<", "").replace(">", "")[:100]


def _clean_desc(t):
    return (t or "").replace("<", "").replace(">", "")[:4900]


# ================================================================== prawdziwe

class Accounts:
    """Kanały zapisane w folderze konta/ – jeden plik tokenu na kanał."""

    def __init__(self, base):
        self.base = base
        self.dir = os.path.join(base, "konta")
        os.makedirs(self.dir, exist_ok=True)
        self.client_secret = os.path.join(base, "client_secret.json")
        self._cache = {}

    def add(self):
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
        if not os.path.exists(self.client_secret):
            raise YTError("Brak pliku client_secret.json w folderze aplikacji (instrukcja w README).")
        flow = InstalledAppFlow.from_client_secrets_file(self.client_secret, SCOPES)
        creds = flow.run_local_server(
            port=0, prompt="select_account consent", open_browser=True,
            authorization_prompt_message="Otwieram logowanie Google w przeglądarce…",
            success_message="Zalogowano. Możesz zamknąć tę kartę i wrócić do aplikacji Live Control.")
        svc = build("youtube", "v3", credentials=creds, cache_discovery=False)
        try:
            res = svc.channels().list(part="snippet", mine=True).execute()
        except Exception as e:
            raise YTError(_err(e))
        if not res.get("items"):
            raise YTError("To konto nie ma kanału YouTube. Przy logowaniu wybierz konto marki z kanałem.")
        ch = res["items"][0]
        with open(os.path.join(self.dir, ch["id"] + ".json"), "w", encoding="utf-8") as f:
            f.write(creds.to_json())
        self._cache.pop(ch["id"], None)
        return {"id": ch["id"], "title": ch["snippet"]["title"]}

    def remove(self, channel_id):
        p = os.path.join(self.dir, channel_id + ".json")
        if os.path.exists(p):
            os.remove(p)
        self._cache.pop(channel_id, None)

    def yt(self, channel_id):
        if channel_id in self._cache:
            return self._cache[channel_id]
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build
        p = os.path.join(self.dir, f"{channel_id}.json")
        if not os.path.exists(p):
            raise YTError("Kanał nie jest zalogowany – dodaj go ponownie w zakładce Połączenie.")
        creds = Credentials.from_authorized_user_file(p, SCOPES)
        if not creds.valid:
            try:
                creds.refresh(Request())
                with open(p, "w", encoding="utf-8") as f:
                    f.write(creds.to_json())
            except Exception:
                raise YTError("Logowanie wygasło (projekt Google w trybie testowym wygasa po 7 dniach). Zaloguj kanał ponownie.")
        import google_auth_httplib2
        import httplib2
        http = google_auth_httplib2.AuthorizedHttp(creds, http=httplib2.Http(timeout=60))
        yt = YouTube(build("youtube", "v3", http=http, cache_discovery=False))
        self._cache[channel_id] = yt
        return yt


class YouTube:
    def __init__(self, svc):
        self.svc = svc
        self.lock = threading.Lock()

    def _x(self, req):
        with self.lock:
            try:
                return req.execute()
            except Exception as e:
                raise YTError(_err(e))

    def list_streams(self):
        r = self._x(self.svc.liveStreams().list(part="id,snippet,cdn,status,contentDetails", mine=True, maxResults=50))
        return [_norm_stream(s) for s in r.get("items", [])]

    def create_stream(self, title):
        body = {"snippet": {"title": title},
                "cdn": {"ingestionType": "rtmp", "resolution": "variable", "frameRate": "variable"},
                "contentDetails": {"isReusable": True}}
        return _norm_stream(self._x(self.svc.liveStreams().insert(part="snippet,cdn,contentDetails,status", body=body)))

    def get_stream(self, sid):
        r = self._x(self.svc.liveStreams().list(part="id,snippet,cdn,status,contentDetails", id=sid))
        if not r.get("items"):
            raise YTError("Nie znaleziono strumienia (klucza) na kanale.")
        return _norm_stream(r["items"][0])

    def create_broadcast(self, title, desc, start_iso, end_iso, privacy, latency):
        body = {
            "snippet": {"title": _clean_title(title), "description": _clean_desc(desc), "scheduledStartTime": start_iso},
            "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False},
            "contentDetails": {"enableAutoStart": False, "enableAutoStop": False, "enableDvr": True,
                               "recordFromStart": True, "latencyPreference": latency,
                               "monitorStream": {"enableMonitorStream": True, "broadcastStreamDelayMs": 0}},
        }
        if end_iso:
            body["snippet"]["scheduledEndTime"] = end_iso
        return _norm_bc(self._x(self.svc.liveBroadcasts().insert(part="snippet,status,contentDetails", body=body)))

    def update_broadcast(self, bid, title, desc, start_iso, end_iso):
        snip = {"title": _clean_title(title), "description": _clean_desc(desc), "scheduledStartTime": start_iso}
        if end_iso:
            snip["scheduledEndTime"] = end_iso
        return _norm_bc(self._x(self.svc.liveBroadcasts().update(part="snippet", body={"id": bid, "snippet": snip})))

    def bind(self, bid, sid):
        return _norm_bc(self._x(self.svc.liveBroadcasts().bind(id=bid, streamId=sid, part="id,snippet,status,contentDetails")))

    def set_thumbnail(self, vid, jpeg_bytes):
        from googleapiclient.http import MediaIoBaseUpload
        media = MediaIoBaseUpload(io.BytesIO(jpeg_bytes), mimetype="image/jpeg", resumable=False)
        r = self._x(self.svc.thumbnails().set(videoId=vid, media_body=media))
        items = r.get("items") or []
        if not items:
            raise YTError(f"YouTube przyjął zapytanie, ale nie zwrócił miniatury (odpowiedź: {json.dumps(r)[:300]})")
        th = items[0]
        best = th.get("maxres") or th.get("standard") or th.get("high") or th.get("default") or {}
        return best.get("url", "")

    def get_broadcasts(self, ids):
        out = {}
        ids = [i for i in ids if i]
        for k in range(0, len(ids), 50):
            r = self._x(self.svc.liveBroadcasts().list(part="id,snippet,status,contentDetails", id=",".join(ids[k:k + 50])))
            for b in r.get("items", []):
                out[b["id"]] = _norm_bc(b)
        return out

    def transition(self, bid, to):
        return _norm_bc(self._x(self.svc.liveBroadcasts().transition(broadcastStatus=to, id=bid, part="id,snippet,status,contentDetails")))

    def delete_broadcast(self, bid):
        self._x(self.svc.liveBroadcasts().delete(id=bid))


# ================================================================== demo

class FakeAccounts:
    def __init__(self):
        self.channels = {"UCdemo-zwykle": "Kanał demo (konto Google)", "UCdemo-marka": "Kanał demo (konto marki)"}
        self.added = []
        self._yt = {}

    def add(self):
        for cid, title in self.channels.items():
            if cid not in self.added:
                self.added.append(cid)
                return {"id": cid, "title": title}
        cid = self.added[0]
        return {"id": cid, "title": self.channels[cid]}

    def remove(self, cid):
        if cid in self.added:
            self.added.remove(cid)

    def yt(self, cid):
        return self._yt.setdefault(cid, FakeYouTube())


class FakeYouTube:
    """Symulacja: vMix „zaczyna nadawać” ok. 4 s po pierwszej prośbie o podgląd."""

    def __init__(self):
        self.streams, self.bcs, self.lock = {}, {}, threading.Lock()
        self.signal_since = None
        self.n = 0

    def _id(self, p):
        self.n += 1
        return f"{p}{self.n:04d}"

    def list_streams(self):
        return [self.get_stream(s) for s in self.streams]

    def create_stream(self, title):
        sid = self._id("STR")
        self.streams[sid] = {"title": title}
        return self.get_stream(sid)

    def get_stream(self, sid):
        if sid not in self.streams:
            raise YTError("Nie znaleziono strumienia.")
        active = self.signal_since is not None and time.time() - self.signal_since > 4
        health = random.choice(["good", "good", "good", "ok"]) if active else "noData"
        issues = []
        if active and health == "ok":
            issues = [{"severity": "warning", "type": "bitrateLow", "reason": "Niski bitrate",
                       "description": "Bitrate strumienia jest niższy niż zalecany dla tej rozdzielczości."}]
        return {"id": sid, "title": self.streams[sid]["title"], "status": "active" if active else "inactive",
                "health": health, "health_pl": HEALTH_PL[health], "issues": issues,
                "address": "rtmp://a.rtmp.youtube.com/live2", "address_rtmps": "rtmps://a.rtmps.youtube.com:443/live2",
                "key": "demo-abcd-efgh-ijkl-mnop", "resolution": "variable", "frameRate": "variable", "reusable": True}

    def vmix_on(self):
        if self.signal_since is None:
            self.signal_since = time.time()

    def create_broadcast(self, title, desc, start_iso, end_iso, privacy, latency):
        bid = self._id("BC")
        self.bcs[bid] = {"title": title, "life": "created", "bound": None, "privacy": privacy, "scheduled": start_iso, "t": 0}
        return self._norm(bid)

    def update_broadcast(self, bid, title, desc, start_iso, end_iso):
        self.bcs[bid].update(title=title, scheduled=start_iso)
        return self._norm(bid)

    def bind(self, bid, sid):
        b = self.bcs[bid]
        b["bound"] = sid
        if b["life"] == "created":
            b["life"] = "ready"
        return self._norm(bid)

    def set_thumbnail(self, vid, data):
        if vid not in self.bcs:
            raise YTError("Brak filmu")
        return f"https://i.ytimg.com/vi/{vid}/maxresdefault.jpg"

    def _tick(self, bid):
        b = self.bcs[bid]
        if b["life"] in ("testStarting", "liveStarting") and time.time() - b["t"] > 2:
            b["life"] = "testing" if b["life"] == "testStarting" else "live"

    def _norm(self, bid):
        self._tick(bid)
        b = self.bcs[bid]
        embed = ('<div style="width:100%;height:100%;display:flex;align-items:center;justify-content:center;'
                 'background:#1B2233;color:#fff;font:600 20px sans-serif">[DEMO] Obraz z vMix: ' + b["title"] + '</div>')
        return {"id": bid, "title": b["title"], "life": b["life"], "privacy": b["privacy"], "bound_stream": b["bound"],
                "embed": embed, "scheduled": b["scheduled"]}

    def get_broadcasts(self, ids):
        return {i: self._norm(i) for i in ids if i in self.bcs}

    def transition(self, bid, to):
        b = self.bcs[bid]
        self._tick(bid)
        stream_active = self.signal_since is not None and time.time() - self.signal_since > 4
        if to in ("testing", "live") and not stream_active:
            raise YTError("Strumień nie jest aktywny – vMix nie nadaje. [errorStreamInactive]")
        allowed = {"testing": ("ready",), "live": ("testing",), "complete": ("testing", "live", "liveStarting")}
        if b["life"] not in allowed[to]:
            raise YTError(f"Niedozwolone przejście z {b['life']} do {to}. [invalidTransition]")
        b["life"] = {"testing": "testStarting", "live": "liveStarting", "complete": "complete"}[to]
        b["t"] = time.time()
        return self._norm(bid)

    def delete_broadcast(self, bid):
        self.bcs.pop(bid, None)
