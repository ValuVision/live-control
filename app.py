"""Live Control dla vMix – lokalna aplikacja do transmisji YouTube.

Uruchomienie:  python app.py          (prawdziwy YouTube)
               python app.py --demo   (symulacja, bez logowania)
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import sys
import threading
import webbrowser
from zoneinfo import ZoneInfo

from flask import Flask, Response, jsonify, request, send_from_directory

import agenda as ag
import thumbs
import updater
from paths import APP_DIR, DATA_DIR, FROZEN, GRAPHICS_DEFAULT, RES_DIR, migrate_old_data
from store import Store
from version import VERSION
from yt import Accounts, FakeAccounts, YTError

BASE = DATA_DIR   # dane użytkownika (stan, konta, client_secret) – poza folderem programu
COST = {"list": 1, "write": 50}
DEFAULTS = {
    "agenda_url": "https://www.leadersforum.pl/en-us/agenda",
    "graphics_folder": GRAPHICS_DEFAULT,
    "privacy": "public",
    "latency": "normal",
    "poll_seconds": 10,
    "title_prefix": "",
    "description_footer": "",
    "timezone": "Europe/Warsaw",
}

app = Flask(__name__, static_folder=os.path.join(RES_DIR, "static"), static_url_path="/static")
PORT = 8765
S = None          # Store
ACC = None        # Accounts / FakeAccounts
DEMO = False
RT = {"preview": set(), "log": [], "busy": threading.Lock()}


# ------------------------------------------------------------------ pomocnicze

def settings():
    s = dict(DEFAULTS)
    s.update(S.data.get("settings") or {})
    return s


def log(msg):
    t = dt.datetime.now().strftime("%H:%M:%S")
    RT["log"].insert(0, {"t": t, "m": msg})
    del RT["log"][200:]


def spend(units):
    today = dt.date.today().isoformat()
    q = S.data.setdefault("quota", {})
    if q.get("day") != today:
        q.clear()
        q.update(day=today, used=0)
    q["used"] += units


def ok(**kw):
    return jsonify({"ok": True, **kw})


def fail(msg, code=400):
    return jsonify({"ok": False, "error": msg}), code


def active():
    cid = S.data.get("active_channel")
    if not cid or cid not in S.data["channels"]:
        raise YTError("Najpierw dodaj (zaloguj) kanał YouTube w zakładce Połączenie.")
    return cid, S.data["channels"][cid], ACC.yt(cid)


def to_iso(date, time_, tz):
    if not date or not time_:
        return None
    d = dt.datetime.fromisoformat(f"{date}T{time_}:00").replace(tzinfo=ZoneInfo(tz))
    return d.isoformat()


def bc_of(it, cid):
    return (it.get("broadcasts") or {}).get(cid)


def content_hash(it, st):
    raw = json.dumps([st["title_prefix"], it.get("title"), it.get("date"), it.get("start"), it.get("end"),
                      it.get("description"), it.get("room"), st["description_footer"]], ensure_ascii=False)
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


def thumb_sig(it, st):
    f = it.get("thumb_file") or ""
    p = os.path.join(st["graphics_folder"], f) if f else ""
    mt = os.path.getmtime(p) if p and os.path.exists(p) else 0
    tpl = thumbs.template_file(st["graphics_folder"]) or ""
    tmt = os.path.getmtime(tpl) if tpl else 0
    raw = json.dumps([f, mt, tpl, tmt, it.get("title"), it.get("date"), it.get("start"), it.get("end"), it.get("room"), it.get("speakers")], ensure_ascii=False)
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


def build_desc(it, st):
    parts = []
    if it.get("room") or it.get("category"):
        parts.append(" · ".join(x for x in (it.get("category"), it.get("room")) if x))
    if it.get("description"):
        parts.append(it["description"])
    if st["description_footer"]:
        parts.append(st["description_footer"])
    return "\n\n".join(parts)


def public_item(it, cid):
    b = bc_of(it, cid) if cid else None
    st = settings()
    return {
        **{k: it.get(k) for k in ("key", "title", "date", "start", "end", "room", "category", "description", "speakers", "include", "thumb_file", "removed")},
        "broadcast": b,
        "needs_sync": bool(it.get("include") and not it.get("removed") and (not b or (b.get("life") not in ("live", "complete", "revoked") and (b.get("hash") != content_hash(it, st) or b.get("thumb") != thumb_sig(it, st))))),
    }


# ------------------------------------------------------------------ strony

@app.get("/")
def index():
    return send_from_directory(os.path.join(RES_DIR, "static"), "index.html")


@app.get("/api/state")
def state():
    cid = S.data.get("active_channel")
    st = settings()
    q = S.data.get("quota") or {}
    used = q.get("used", 0) if q.get("day") == dt.date.today().isoformat() else 0
    return ok(
        demo=DEMO,
        channels=[{"id": k, "title": v["title"], "stream_id": v.get("stream_id")} for k, v in S.data["channels"].items()],
        active_channel=cid,
        settings=st,
        items=[public_item(i, cid) for i in S.data["items"]],
        draft=S.data.get("draft"),
        approved_at=S.data.get("approved_at"),
        agenda_source=S.data.get("agenda_source"),
        graphics=[f for f in thumbs.list_graphics(st["graphics_folder"])],
        template=os.path.basename(thumbs.template_file(st["graphics_folder"]) or ""),
        quota_used=used,
        log=RT["log"][:30],
        client_secret=os.path.exists(os.path.join(BASE, "client_secret.json")) or DEMO,
        version=VERSION,
        data_dir=DATA_DIR,
        frozen=FROZEN,
        update={k: updater.STATE[k] for k in ("checked", "available", "latest", "notes", "error", "applying")},
    )


@app.post("/api/client_secret")
def upload_client_secret():
    f = request.files.get("file")
    if not f:
        return fail("Nie wybrano pliku.")
    raw = f.read()
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception:
        return fail("To nie jest plik JSON z Google Cloud.")
    if "installed" not in data:
        if "web" in data:
            return fail("To klucz typu „Aplikacja internetowa”. W Google Cloud utwórz klienta typu „Aplikacja komputerowa” i pobierz jego JSON.")
        return fail("To nie jest plik klienta OAuth z Google Cloud (client_secret…json).")
    with open(os.path.join(BASE, "client_secret.json"), "wb") as out:
        out.write(raw)
    log("Wczytano client_secret.json")
    return ok()


@app.post("/api/update/check")
def update_check():
    updater.check()
    return ok(update=updater.STATE)


@app.post("/api/update/apply")
def update_apply():
    body = request.get_json(force=True) or {}
    cid = S.data.get("active_channel")
    live = [i["title"] for i in S.data["items"] if (bc_of(i, cid) or {}).get("life") in ("live", "liveStarting")] if cid else []
    if live and not body.get("force"):
        return fail("Trwa transmisja na żywo: " + ", ".join(live) + ". Zaktualizuj po jej zakończeniu.")
    try:
        S.save()
        updater.apply(PORT)
    except Exception as e:
        updater.STATE["applying"] = False
        return fail(f"Aktualizacja nieudana: {e}")
    return ok()


@app.post("/api/settings")
def save_settings():
    body = request.get_json(force=True) or {}
    cur = S.data.setdefault("settings", {})
    for k in DEFAULTS:
        if k in body:
            v = body[k]
            if k == "poll_seconds":
                v = max(3, min(120, int(v)))
            cur[k] = v
    if "agenda_url" in body and body["agenda_url"] != settings().get("agenda_url"):
        S.data["agenda_source"] = None
    os.makedirs(settings()["graphics_folder"], exist_ok=True)
    S.save()
    return ok()


# ------------------------------------------------------------------ kanały i klucz

@app.post("/api/channels/add")
def add_channel():
    try:
        ch = ACC.add()
    except YTError as e:
        return fail(str(e))
    except Exception as e:
        return fail(f"Logowanie nieudane: {e}")
    spend(1)
    old = S.data["channels"].get(ch["id"], {})
    S.data["channels"][ch["id"]] = {"title": ch["title"], "stream_id": old.get("stream_id")}
    S.data["active_channel"] = ch["id"]
    S.save()
    log(f"Zalogowano kanał: {ch['title']}")
    return ok(channel=ch)


@app.post("/api/channels/active")
def set_active():
    cid = (request.get_json(force=True) or {}).get("id")
    if cid not in S.data["channels"]:
        return fail("Nieznany kanał")
    S.data["active_channel"] = cid
    RT["preview"].clear()
    S.save()
    return ok()


@app.post("/api/channels/remove")
def remove_channel():
    cid = (request.get_json(force=True) or {}).get("id")
    ACC.remove(cid)
    S.data["channels"].pop(cid, None)
    if S.data.get("active_channel") == cid:
        S.data["active_channel"] = next(iter(S.data["channels"]), None)
    S.save()
    return ok()


@app.get("/api/streams")
def streams():
    try:
        _, _, yt = active()
        spend(COST["list"])
        return ok(streams=yt.list_streams())
    except YTError as e:
        return fail(str(e))


@app.post("/api/stream")
def choose_stream():
    body = request.get_json(force=True) or {}
    try:
        cid, ch, yt = active()
        if body.get("create"):
            s = yt.create_stream(body.get("title") or "vMix – stały klucz (Live Control)")
            spend(COST["write"])
            log("Utworzono nowy stały klucz dla vMix")
        else:
            s = yt.get_stream(body["id"])
            spend(COST["list"])
        ch["stream_id"] = s["id"]
        S.save()
        return ok(stream=s)
    except YTError as e:
        return fail(str(e))


@app.get("/api/stream")
def stream_info():
    try:
        cid, ch, yt = active()
        if not ch.get("stream_id"):
            return ok(stream=None)
        spend(COST["list"])
        return ok(stream=yt.get_stream(ch["stream_id"]))
    except YTError as e:
        return fail(str(e))


# ------------------------------------------------------------------ agenda

@app.post("/api/agenda/refresh")
def refresh_agenda():
    st = settings()
    if not RT["busy"].acquire(blocking=False):
        return fail("Trwa inna operacja – poczekaj chwilę.")
    try:
        sessions, src, how = ag.fetch_agenda(st["agenda_url"], S.data.get("agenda_source"),
                                             os.path.join(BASE, "agenda_surowe.json"))
    except ag.AgendaError as e:
        return fail(str(e))
    except Exception as e:
        return fail(f"Błąd pobierania agendy: {e}")
    finally:
        RT["busy"].release()
    if src:
        S.data["agenda_source"] = src
    approved = [i for i in S.data["items"] if not i.get("removed")]
    draft = ag.diff(sessions, approved)
    files = thumbs.list_graphics(st["graphics_folder"])
    for n, d in enumerate(draft):
        if not d.get("thumb_file"):
            d["thumb_file"] = thumbs.auto_match(d, n, files)
    S.data["draft"] = {"fetched_at": dt.datetime.now().isoformat(timespec="minutes"), "how": how, "items": draft}
    S.save()
    counts = {}
    for d in draft:
        counts[d["change"]] = counts.get(d["change"], 0) + 1
    log(f"Pobrano agendę ({how}): {len(sessions)} sesji")
    return ok(counts=counts)


@app.post("/api/agenda/discard")
def discard_draft():
    S.data["draft"] = None
    S.save()
    return ok()


@app.post("/api/agenda/approve")
def approve():
    body = request.get_json(force=True) or {}
    rows = body.get("items") or []
    draft = {d["key"]: d for d in ((S.data.get("draft") or {}).get("items") or [])}
    existing = {i["key"]: i for i in S.data["items"]}
    new_items = []
    for r in rows:
        base = draft.get(r["key"]) or existing.get(r["key"]) or {}
        it = dict(existing.get(r["key"], {}))
        for f in ("title", "date", "start", "end", "room", "category", "description", "speakers"):
            it[f] = r.get(f, base.get(f, it.get(f)))
        it["key"] = r["key"]
        it["include"] = bool(r.get("include"))
        it["thumb_file"] = r.get("thumb_file", base.get("thumb_file", ""))
        it["removed"] = base.get("change") == "removed" and not it["include"]
        it.setdefault("broadcasts", {})
        new_items.append(it)
    keys = {i["key"] for i in new_items}
    for old in S.data["items"]:        # punkty z oknami, których nie ma w nowej liście – zostają jako usunięte
        if old["key"] not in keys and old.get("broadcasts"):
            old["removed"] = True
            old["include"] = False
            new_items.append(old)
    new_items.sort(key=lambda i: (i.get("date") or "9999", i.get("start") or "99"))
    S.data["items"] = new_items
    S.data["draft"] = None
    S.data["approved_at"] = dt.datetime.now().isoformat(timespec="minutes")
    S.save()
    log(f"Zatwierdzono agendę ({sum(1 for i in new_items if i['include'])} punktów do transmisji)")
    return ok()


@app.post("/api/item/<key>")
def edit_item(key):
    it = S.item(key)
    if not it:
        return fail("Brak punktu")
    body = request.get_json(force=True) or {}
    for f in ("title", "date", "start", "end", "description", "thumb_file", "include"):
        if f in body:
            it[f] = body[f]
    S.save()
    return ok()


@app.get("/api/thumb/<key>")
def thumb(key):
    st = settings()
    it = S.item(key)
    if not it and S.data.get("draft"):
        it = next((d for d in S.data["draft"]["items"] if d["key"] == key), None)
    if not it:
        return fail("Brak punktu", 404)
    it = dict(it)
    if "file" in request.args:
        it["thumb_file"] = request.args["file"]
    img = thumbs.thumbnail_bytes(it, st["graphics_folder"])
    return Response(img, mimetype="image/jpeg", headers={"Cache-Control": "no-store"})


@app.get("/grafiki/<path:name>")
def graphic(name):
    return send_from_directory(settings()["graphics_folder"], name)


# ------------------------------------------------------------------ okna transmisji

@app.post("/api/broadcasts/sync")
def sync():
    st = settings()
    try:
        cid, ch, yt = active()
    except YTError as e:
        return fail(str(e))
    if not ch.get("stream_id"):
        return fail("Najpierw wybierz albo utwórz stały klucz dla vMix (zakładka Połączenie).")
    if not RT["busy"].acquire(blocking=False):
        return fail("Trwa inna operacja – poczekaj chwilę.")
    results = []
    try:
        for it in S.data["items"]:
            if not it.get("include") or it.get("removed"):
                continue
            label = f"{it.get('start') or ''} {it['title']}"
            if not it.get("date") or not it.get("start"):
                results.append({"key": it["key"], "title": label, "status": "błąd", "msg": "Brak daty lub godziny – uzupełnij w agendzie."})
                continue
            start_iso = to_iso(it["date"], it["start"], st["timezone"])
            end_iso = to_iso(it["date"], it.get("end"), st["timezone"]) if it.get("end") else None
            now = dt.datetime.now(ZoneInfo(st["timezone"]))
            note = ""
            if dt.datetime.fromisoformat(start_iso) < now + dt.timedelta(minutes=1):
                start_iso = (now + dt.timedelta(minutes=2)).replace(microsecond=0).isoformat()
                end_iso = None
                note = "godzina minęła – zaplanowano na teraz"
            title = (st["title_prefix"] + it["title"]).strip()
            desc = build_desc(it, st)
            h, ts = content_hash(it, st), thumb_sig(it, st)
            b = bc_of(it, cid)
            try:
                if not b:
                    bc = yt.create_broadcast(title, desc, start_iso, end_iso, st["privacy"], st["latency"])
                    spend(COST["write"])
                    bc = yt.bind(bc["id"], ch["stream_id"])
                    spend(COST["write"])
                    b = {"id": bc["id"], "hash": h, "life": bc["life"], "thumb": None}
                    it.setdefault("broadcasts", {})[cid] = b
                    status = "utworzono"
                else:
                    if b.get("life") in ("live", "complete", "revoked", "liveStarting"):
                        results.append({"key": it["key"], "title": label, "status": "pominięto", "msg": "Transmisja trwa lub jest zakończona."})
                        continue
                    status = "bez zmian"
                    if b.get("hash") != h:
                        yt.update_broadcast(b["id"], title, desc, start_iso, end_iso)
                        spend(COST["write"])
                        b["hash"] = h
                        status = "zaktualizowano"
                if b.get("thumb") != ts:
                    err = upload_thumb(yt, it, b, st, ts)
                    if err:
                        note = (note + "; " if note else "") + f"MINIATURA NIE PRZESZŁA: {err}"
                    elif status == "bez zmian":
                        status = "nowa miniatura"
                results.append({"key": it["key"], "title": label, "status": status, "msg": note})
            except YTError as e:
                results.append({"key": it["key"], "title": label, "status": "błąd", "msg": str(e)})
            S.save()
    finally:
        RT["busy"].release()
    done = sum(1 for r in results if r["status"] in ("utworzono", "zaktualizowano", "nowa miniatura"))
    log(f"Okna transmisji: {done} zmian, {sum(1 for r in results if r['status'] == 'błąd')} błędów")
    return ok(results=results)


def thumb_error_text(e):
    t = str(e)
    if "forbidden" in t.lower() or "permission" in t.lower() or "403" in t:
        return (t + " → Kanał nie ma uprawnień do własnych miniatur. YouTube Studio → Ustawienia → Kanał → "
                "Dostępność funkcji → Funkcje średnio zaawansowane (weryfikacja telefonem; aktywacja może potrwać do 24 h).")
    return t


def upload_thumb(yt, it, b, st, ts=None):
    """Wysyła miniaturę; zwraca None albo opis błędu (zapisywany przy punkcie)."""
    try:
        data = thumbs.thumbnail_bytes(it, st["graphics_folder"])
    except Exception as e:
        b["thumb_error"] = f"nie udało się przygotować obrazu: {e}"
        log(f"Miniatura – błąd obrazu ({it['title']}): {e}")
        return b["thumb_error"]
    try:
        url = yt.set_thumbnail(b["id"], data)
        spend(COST["write"])
        b["thumb_url"] = url
    except Exception as e:
        b["thumb_error"] = thumb_error_text(e)
        log(f"Miniatura NIE wysłana ({it['title']}): {e}")
        return b["thumb_error"]
    b["thumb"] = ts or thumb_sig(it, st)
    b["thumb_error"] = None
    b["thumb_at"] = dt.datetime.now().strftime("%d.%m %H:%M")
    log(f"Miniatura wysłana: {it['title']} ({len(data) // 1024} KB) → YouTube: {url or 'brak adresu'}")
    return None


@app.post("/api/broadcasts/thumbs")
def resend_thumbs():
    st = settings()
    only_failed = (request.get_json(force=True) or {}).get("only_failed", False)
    try:
        cid, ch, yt = active()
    except YTError as e:
        return fail(str(e))
    results = []
    for it in S.data["items"]:
        b = bc_of(it, cid)
        if not b or it.get("removed") or b.get("life") in ("complete", "revoked", "deleted"):
            continue
        if only_failed and not b.get("thumb_error") and b.get("thumb"):
            continue
        err = upload_thumb(yt, it, b, st)
        results.append({"key": it["key"], "title": f"{it.get('start') or ''} {it['title']}",
                        "status": "błąd" if err else "nowa miniatura", "msg": err or ""})
        S.save()
    return ok(results=results)


@app.post("/api/broadcasts/refresh")
def refresh_status():
    try:
        cid, ch, yt = active()
        items = [i for i in S.data["items"] if bc_of(i, cid)]
        got = yt.get_broadcasts([bc_of(i, cid)["id"] for i in items])
        spend(max(1, (len(items) + 49) // 50))
        for i in items:
            b = bc_of(i, cid)
            if b["id"] in got:
                b["life"] = got[b["id"]]["life"]
            else:
                b["life"] = "deleted"
        S.save()
        return ok()
    except YTError as e:
        return fail(str(e))


@app.post("/api/broadcasts/<key>/delete")
def delete_bc(key):
    it = S.item(key)
    try:
        cid, ch, yt = active()
        b = bc_of(it, cid) if it else None
        if not b:
            return fail("Ten punkt nie ma okna transmisji na tym kanale.")
        if b.get("life") not in ("deleted",):
            yt.delete_broadcast(b["id"])
            spend(COST["write"])
        it["broadcasts"].pop(cid, None)
        if it.get("removed"):
            S.data["items"].remove(it)
        S.save()
        log(f"Usunięto okno transmisji: {it['title']}")
        return ok()
    except YTError as e:
        return fail(str(e))


# ------------------------------------------------------------------ sterowanie

def control_status(key, want_preview=False):
    cid, ch, yt = active()
    it = S.item(key)
    b = bc_of(it, cid) if it else None
    if not b:
        raise YTError("Ten punkt nie ma jeszcze okna transmisji – utwórz je w zakładce Agenda.")
    if not ch.get("stream_id"):
        raise YTError("Brak stałego klucza dla vMix.")
    if want_preview:
        RT["preview"].add(b["id"])
        if DEMO:
            yt.vmix_on()
    got = yt.get_broadcasts([b["id"]])
    spend(1)
    if b["id"] not in got:
        raise YTError("Okno transmisji zostało usunięte na YouTube. Utwórz je ponownie w zakładce Agenda.")
    bc = got[b["id"]]
    stream = yt.get_stream(ch["stream_id"])
    spend(1)
    note = ""
    if b["id"] in RT["preview"] and bc["life"] in ("created", "ready"):
        if bc["bound_stream"] != ch["stream_id"]:
            bc = yt.bind(b["id"], ch["stream_id"])
            spend(COST["write"])
        if stream["status"] == "active":
            try:
                bc = yt.transition(b["id"], "testing")
                spend(COST["write"])
                log(f"Podgląd uruchomiony: {it['title']}")
            except YTError as e:
                note = f"YouTube nie uruchomił podglądu: {e}"
        else:
            note = "Czekam na sygnał z vMix… (w vMix włącz Stream)"
    b["life"] = bc["life"]
    S.save()
    preview_on = stream["status"] == "active" and bc["life"] == "testing"
    return {
        "key": key, "title": it["title"], "broadcast": bc, "stream": stream,
        "preview_requested": b["id"] in RT["preview"],
        "can_start": preview_on,
        "can_stop": bc["life"] in ("live", "liveStarting"),
        "note": note,
        "studio_url": f"https://studio.youtube.com/video/{b['id']}/livestreaming",
        "watch_url": f"https://www.youtube.com/watch?v={b['id']}",
    }


@app.get("/api/control/<key>")
def control_get(key):
    try:
        return ok(status=control_status(key))
    except YTError as e:
        return fail(str(e))


@app.post("/api/control/<key>/preview")
def control_preview(key):
    try:
        return ok(status=control_status(key, want_preview=True))
    except YTError as e:
        return fail(str(e))


@app.post("/api/control/<key>/start")
def control_start(key):
    try:
        s = control_status(key)
        if not s["can_start"]:
            return fail("START niedostępny – nie ma podglądu (YouTube nie odbiera sygnału z vMix albo transmisja nie jest w trybie podglądu).")
        cid, ch, yt = active()
        bc = yt.transition(s["broadcast"]["id"], "live")
        spend(COST["write"])
        S.item(key)["broadcasts"][cid]["life"] = bc["life"]
        S.save()
        log(f"START: {s['title']}")
        return ok(status=control_status(key))
    except YTError as e:
        return fail(str(e))


@app.post("/api/control/<key>/stop")
def control_stop(key):
    try:
        cid, ch, yt = active()
        it = S.item(key)
        b = bc_of(it, cid)
        bc = yt.transition(b["id"], "complete")
        spend(COST["write"])
        b["life"] = bc["life"]
        RT["preview"].discard(b["id"])
        S.save()
        log(f"STOP: {it['title']}")
        return ok(status=control_status(key))
    except YTError as e:
        return fail(str(e))


# ------------------------------------------------------------------ demo

@app.get("/demo/agenda.json")
def demo_agenda():
    days = []
    sessions = [
        ("2027-01-18", "09:00", "09:30", "Opening of Leaders Forum 2027", "Main Hall", "Keynote", ["Anna Kowalska"]),
        ("2027-01-18", "09:30", "10:30", "Europe's competitiveness: the next decade", "Main Hall", "Panel", ["Jan Nowak", "Maria Wiśniewska", "Piotr Zieliński"]),
        ("2027-01-18", "11:00", "11:45", "Energy security and the green transition", "Studio", "Debate", ["Ewa Lis"]),
        ("2027-01-19", "10:00", "11:00", "AI and the future of work", "Main Hall", "Panel", ["Tomasz Kamiński", "Olga Wójcik"]),
        ("2027-01-19", "12:00", "12:30", "Fireside chat", "Studio", "Interview", ["Krzysztof Lewandowski"]),
    ]
    for n, (d, a, b, t, room, cat, sp) in enumerate(sessions):
        if not days or days[-1]["date"] != d:
            days.append({"date": d + "T00:00:00", "items": []})
        days[-1]["items"].append({
            "imppld_id": 1000 + n, "timeFromString": a, "timeToString": b, "imppld_tytul": t,
            "imppl_nazwaObsz": room, "ims_nazwa": cat,
            "speakers": [{"uz_imie": x.split()[0], "uz_nazwisko": x.split()[1], "isModerator": i == 0 and len(sp) > 2} for i, x in enumerate(sp)],
        })
    return jsonify({"days": days})


# ------------------------------------------------------------------ start

def no_quickedit():
    """Windows: kliknięcie w okno konsoli (QuickEdit) wstrzymuje program – wyłączamy to."""
    if os.name != "nt":
        return
    try:
        import ctypes
        k = ctypes.windll.kernel32
        h = k.GetStdHandle(-10)
        mode = ctypes.c_uint32()
        if k.GetConsoleMode(h, ctypes.byref(mode)):
            k.SetConsoleMode(h, (mode.value & ~0x0040) | 0x0080)
    except Exception:
        pass


def already_running(port):
    try:
        import requests
        return requests.get(f"http://127.0.0.1:{port}/api/state", timeout=2).ok
    except Exception:
        return False


def main():
    global S, ACC, DEMO, PORT
    no_quickedit()
    if os.name == "nt":
        os.system(f"title Live Control {VERSION} - nie zamykaj tego okna podczas pracy")
    p = argparse.ArgumentParser()
    p.add_argument("--demo", action="store_true")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-browser", action="store_true")
    a = p.parse_args()
    DEMO = a.demo
    PORT = a.port
    url = f"http://127.0.0.1:{a.port}/"
    if already_running(a.port):
        print("Live Control już działa – otwieram okno w przeglądarce.")
        webbrowser.open(url)
        return
    moved = None if DEMO else migrate_old_data()
    if DEMO and os.path.exists(os.path.join(BASE, "stan_demo.json")):
        os.remove(os.path.join(BASE, "stan_demo.json"))   # demo zawsze od zera
    S = Store(os.path.join(BASE, "stan_demo.json" if DEMO else "stan.json"))
    ACC = FakeAccounts() if DEMO else Accounts(BASE)
    if DEMO:
        S.data.setdefault("settings", {})["agenda_url"] = f"http://127.0.0.1:{a.port}/demo/agenda.json"
        for cid in S.data["channels"]:
            if cid not in ACC.added:
                ACC.added.append(cid)
    os.makedirs(settings()["graphics_folder"], exist_ok=True)
    if moved:
        log(f"Przeniesiono dane ze starej wersji: {moved}")
    if not DEMO:
        updater.check_async()
    print(f"\n  Live Control {VERSION} działa: {url}\n  Dane: {DATA_DIR}\n  (zamknij to okno, aby wyłączyć aplikację)\n")
    if not a.no_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    app.run(host="127.0.0.1", port=a.port, threaded=True, debug=False)


if __name__ == "__main__":
    main()
