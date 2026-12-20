"""Pobieranie agendy ze strony.

Strona leadersforum.pl doczytuje sesje skryptem (JSON). Aplikacja:
  1. jeśli zna już źródło JSON (wykryte wcześniej) – pobiera je bezpośrednio,
  2. w przeciwnym razie otwiera stronę w niewidocznej przeglądarce (Playwright),
     przechwytuje odpowiedzi JSON i wybiera te, w których są sesje,
  3. gdy JSON-a nie ma – czyta gotową, wyrenderowaną stronę (HTML).
Surowe dane zapisywane są do agenda_surowe.json (do diagnozy).
"""
import datetime as dt
import hashlib
import html as htmllib
import json
import re
import unicodedata

import requests

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"

TIME_RE = re.compile(r"(?<!\d)([01]?\d|2[0-3])[:.]([0-5]\d)(?!\d)")
RANGE_RE = re.compile(r"(?<!\d)([01]?\d|2[0-3])[:.]([0-5]\d)\s*(?:-|–|—|to|do)\s*([01]?\d|2[0-3])[:.]([0-5]\d)(?!\d)")
DOTNET_DATE = re.compile(r"/Date\((-?\d+)")
MONTHS = {
    "stycznia": 1, "styczeń": 1, "lutego": 2, "luty": 2, "marca": 3, "marzec": 3, "kwietnia": 4, "kwiecień": 4,
    "maja": 5, "maj": 5, "czerwca": 6, "czerwiec": 6, "lipca": 7, "lipiec": 7, "sierpnia": 8, "sierpień": 8,
    "września": 9, "wrzesień": 9, "października": 10, "październik": 10, "listopada": 11, "listopad": 11,
    "grudnia": 12, "grudzień": 12,
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6, "july": 7, "august": 8,
    "september": 9, "october": 10, "november": 11, "december": 12,
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
}
DATE_NUM = re.compile(r"(?<!\d)(\d{1,2})[./](\d{1,2})[./](\d{4})(?!\d)")
DATE_ISO = re.compile(r"(?<!\d)(\d{4})-(\d{1,2})-(\d{1,2})")
DATE_WORD = re.compile(r"(?<!\d)(\d{1,2})(?:st|nd|rd|th)?\s+(" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\.?(?:,?\s+(\d{4}))?", re.I)
DATE_WORD_EN = re.compile(r"(" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(\d{4}))?", re.I)


class AgendaError(Exception):
    pass


# ---------------------------------------------------------------- pomocnicze

def slug(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def strip_html(s):
    if not isinstance(s, str):
        return ""
    s = re.sub(r"<br\s*/?>|</p>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = htmllib.unescape(s)
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", s)).strip()


def parse_date(v, default_year=None):
    """Zwraca 'YYYY-MM-DD' albo None."""
    if v is None:
        return None
    if isinstance(v, (int, float)) and v > 10**11:  # ms od epoki
        return dt.datetime.fromtimestamp(v / 1000).date().isoformat()
    if not isinstance(v, str):
        return None
    m = DOTNET_DATE.search(v)
    if m:
        return dt.datetime.fromtimestamp(int(m.group(1)) / 1000).date().isoformat()
    m = DATE_ISO.search(v)
    if m:
        try:
            return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except ValueError:
            pass
    m = DATE_NUM.search(v)
    if m:
        try:
            return dt.date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
        except ValueError:
            pass
    year = default_year or dt.date.today().year
    m = DATE_WORD.search(v)
    if m:
        try:
            return dt.date(int(m.group(3) or year), MONTHS[m.group(2).lower()], int(m.group(1))).isoformat()
        except (ValueError, KeyError):
            pass
    m = DATE_WORD_EN.search(v)
    if m:
        try:
            return dt.date(int(m.group(3) or year), MONTHS[m.group(1).lower()], int(m.group(2))).isoformat()
        except (ValueError, KeyError):
            pass
    return None


def parse_time(v):
    if isinstance(v, str):
        m = re.search(r"T(\d{2}):(\d{2})", v)
        if m:
            return f"{m.group(1)}:{m.group(2)}"
        m = TIME_RE.search(v)
        if m:
            return f"{int(m.group(1)):02d}:{m.group(2)}"
    return None


def item_key(raw_id, title, date):
    if raw_id not in (None, ""):
        return "id-" + slug(str(raw_id))[:40]
    return hashlib.sha1(f"{slug(title)}|{date}".encode()).hexdigest()[:12]


# ------------------------------------------------- odczyt sesji z danych JSON

def _lk(d):
    return {k.lower(): k for k in d.keys() if isinstance(k, str)}


def _find_key(d, exact, contains=(), exclude=()):
    low = _lk(d)
    for e in exact:
        if e.lower() in low and d[low[e.lower()]] not in (None, ""):
            return low[e.lower()]
    for kl, k in low.items():
        if any(c in kl for c in contains) and not any(x in kl for x in exclude):
            if d[k] not in (None, "") and not isinstance(d[k], (dict, list)):
                return k
    return None


def _title(d):
    k = _find_key(d, ["imppld_tytul", "tytul", "title", "sessionTitle", "temat", "topic"], ("tytul", "title", "temat"), ("sub", "uz_"))
    return strip_html(d[k]) if k else None


def _times(d):
    start = end = None
    k = _find_key(d, ["timeFromString", "timeFrom", "godzinaOd", "start", "startTime", "from", "godzOd"], ("timefrom", "godzod", "godzinaod", "starttime", "time_from"))
    if k:
        start = parse_time(str(d[k]))
    k = _find_key(d, ["timeToString", "timeTo", "godzinaDo", "end", "endTime", "to", "godzDo"], ("timeto", "godzdo", "godzinado", "endtime", "time_to"))
    if k:
        end = parse_time(str(d[k]))
    if not start:  # zakres w jednym polu
        for kl, k2 in _lk(d).items():
            v = d[k2]
            if isinstance(v, str) and ("time" in kl or "godz" in kl or "hour" in kl):
                m = RANGE_RE.search(v)
                if m:
                    start = f"{int(m.group(1)):02d}:{m.group(2)}"
                    end = f"{int(m.group(3)):02d}:{m.group(4)}"
                    break
                start = start or parse_time(v)
    if not start:  # pełna data z godziną (ISO)
        for kl, k2 in _lk(d).items():
            v = d[k2]
            if isinstance(v, str) and re.search(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", v) and ("start" in kl or "from" in kl or "od" in kl or "date" in kl or "data" in kl):
                start = parse_time(v)
                break
    return start, end


def _date_from(d):
    low = _lk(d)
    for kl, k in low.items():
        if any(x in kl for x in ("date", "data", "dzien", "day", "start", "from")):
            got = parse_date(d[k]) if not isinstance(d[k], (dict, list)) else None
            if got:
                return got
    return None


def _room(d):
    k = _find_key(d, ["imppl_nazwaObsz", "room", "sala", "location", "miejsce", "stage"], ("obsz", "sala", "room", "location", "miejsc", "stage"), ("id",))
    return strip_html(str(d[k])) if k else ""


def _category(d):
    k = _find_key(d, ["ims_nazwa", "category", "kategoria", "format", "type"], ("kategor", "category", "format"), ("id",))
    return strip_html(str(d[k])) if k else ""


def _desc(d):
    k = _find_key(d, ["imppld_opis", "opis", "description", "lead", "abstract"], ("opis", "desc", "lead", "abstract"), ("id",))
    return strip_html(d[k]) if k else ""


def _id(d):
    low = _lk(d)
    for pref in ("imppld_id", "imppl_id", "id", "sessionid"):
        if pref in low and d[low[pref]] not in (None, ""):
            return d[low[pref]]
    for kl, k in low.items():
        if kl.endswith("_id") and "uz" not in kl and isinstance(d[k], (int, str)) and d[k] not in ("", None):
            return d[k]
    return None


def _speakers(d):
    names = []
    for v in d.values():
        if isinstance(v, list):
            for p in v:
                if not isinstance(p, dict):
                    continue
                low = _lk(p)
                first = p.get(low.get("uz_imie")) or p.get(low.get("imie")) or p.get(low.get("firstname")) or ""
                last = p.get(low.get("uz_nazwisko")) or p.get(low.get("nazwisko")) or p.get(low.get("lastname")) or ""
                full = (f"{first} {last}".strip()) or (p.get(low.get("name")) if low.get("name") else "")
                if full and isinstance(full, str):
                    mod = any("moder" in kl and p[k] for kl, k in low.items())
                    names.append(strip_html(full) + (" (moderator)" if mod else ""))
    return names


def extract_sessions(obj):
    """Szuka w dowolnej strukturze JSON obiektów wyglądających na sesje."""
    out = []

    def walk(o, ctx_date):
        if isinstance(o, dict):
            here = _date_from(o) or ctx_date
            title = _title(o)
            start, end = _times(o)
            if title and start:
                date = here
                speakers = _speakers(o)
                desc_parts = []
                if speakers:
                    desc_parts.append(", ".join(speakers))
                d = _desc(o)
                if d:
                    desc_parts.append(d)
                out.append({
                    "raw_id": _id(o), "title": title, "date": date or "", "start": start, "end": end or "",
                    "room": _room(o), "category": _category(o), "speakers": speakers,
                    "description": "\n\n".join(desc_parts),
                })
                return
            for v in o.values():
                walk(v, here)
        elif isinstance(o, list):
            for v in o:
                walk(v, ctx_date)

    walk(obj, None)
    return out


def _maybe_json(text):
    try:
        data = json.loads(text)
    except Exception:
        return None
    if isinstance(data, dict) and set(data.keys()) == {"d"} and isinstance(data["d"], str):  # ASP.NET
        try:
            data = json.loads(data["d"])
        except Exception:
            pass
    return data


# --------------------------------------------------------- odczyt z HTML

def sessions_from_html(html_text):
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html_text, "html.parser")
    for t in soup(["script", "style", "noscript"]):
        t.decompose()
    cands = []
    for el in soup.find_all(["li", "tr", "article", "div", "section"]):
        if el.name == "div" or el.name == "section":
            cls = " ".join(el.get("class", [])) + " " + (el.get("id") or "")
            if not re.search(r"agenda|session|item|event|program|punkt|slot", cls, re.I):
                continue
        text = el.get_text(" ", strip=True)
        if len(text) > 1500 or "{{" in text:
            continue
        clean = DATE_NUM.sub(" ", text)
        times = RANGE_RE.findall(clean) or TIME_RE.findall(clean)
        if len(RANGE_RE.findall(clean)) == 1 or (not RANGE_RE.findall(clean) and len(TIME_RE.findall(clean)) == 1):
            if el.find(["h2", "h3", "h4", "h5", "strong", "b"]):
                cands.append(el)
    chosen = [e for e in cands if not any(a in cands for a in e.parents)]
    out = []
    for el in chosen:
        text = el.get_text("\n", strip=True)
        m = RANGE_RE.search(text)
        if m:
            start, end = f"{int(m.group(1)):02d}:{m.group(2)}", f"{int(m.group(3)):02d}:{m.group(4)}"
        else:
            start, end = parse_time(text), ""
        h = el.find(["h2", "h3", "h4", "h5", "strong", "b"])
        title = h.get_text(" ", strip=True) if h else text.split("\n")[0]
        prev = el.find_previous(string=lambda s: parse_date(s) is not None)
        out.append({"raw_id": None, "title": title, "date": parse_date(prev) if prev else "", "start": start, "end": end,
                    "room": "", "category": "", "speakers": [], "description": ""})
    return out


# ------------------------------------------------------------- pobieranie

def _replay(src):
    headers = {"User-Agent": UA, **(src.get("headers") or {})}
    if src.get("method", "GET").upper() == "POST":
        r = requests.post(src["url"], data=src.get("post") or "", headers=headers, timeout=30)
    else:
        r = requests.get(src["url"], headers=headers, timeout=30)
    r.raise_for_status()
    return r.text


def _browser_capture(url):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise AgendaError("Brak modułu Playwright.")
    responses = []
    with sync_playwright() as p:
        browser = None
        for opts in ({"channel": "msedge"}, {"channel": "chrome"}, {}):   # Edge jest w każdym Windowsie
            try:
                browser = p.chromium.launch(**opts)
                break
            except Exception as e:
                last = e
        if browser is None:
            raise AgendaError(f"Nie udało się uruchomić przeglądarki do odczytu agendy (Edge/Chrome): {last}")
        page = browser.new_page(user_agent=UA)
        page.on("response", lambda r: responses.append(r))
        page.goto(url, wait_until="networkidle", timeout=90000)
        page.wait_for_timeout(2500)
        html_text = page.content()
        captured = []
        for r in responses:
            try:
                if r.request.resource_type not in ("xhr", "fetch") and "json" not in (r.headers.get("content-type") or ""):
                    continue
                body = r.text()
                hdr = {k: v for k, v in r.request.headers.items() if k.lower() in ("content-type", "accept", "x-requested-with")}
                captured.append({"url": r.url, "method": r.request.method, "post": r.request.post_data, "headers": hdr, "body": body})
            except Exception:
                continue
        browser.close()
    return captured, html_text


def fetch_agenda(url, known_source=None, raw_dump_path=None):
    """Zwraca (lista_sesji, źródło_do_zapamiętania, opis_skąd)."""
    if known_source:
        try:
            data = _maybe_json(_replay(known_source))
            sessions = extract_sessions(data) if data is not None else []
            if sessions:
                _dump(raw_dump_path, data)
                return finalize(sessions), known_source, "zapamiętane źródło danych"
        except Exception:
            pass
    # bezpośrednio JSON (np. tryb demo lub podany adres API)
    try:
        r = requests.get(url, headers={"User-Agent": UA}, timeout=30)
        r.raise_for_status()
        data = _maybe_json(r.text)
        if data is not None:
            sessions = extract_sessions(data)
            if sessions:
                _dump(raw_dump_path, data)
                return finalize(sessions), {"url": url, "method": "GET"}, "adres JSON"
        static = sessions_from_html(r.text)
    except requests.RequestException as e:
        raise AgendaError(f"Nie udało się pobrać strony: {e}")
    captured, rendered = _browser_capture(url)
    best, best_src, all_data = [], None, []
    seen = set()
    for c in captured:
        data = _maybe_json(c["body"])
        if data is None:
            continue
        found = extract_sessions(data)
        if found:
            all_data.append({"url": c["url"], "data": data})
            new = [s for s in found if (s["title"], s["date"], s["start"]) not in seen]
            seen.update((s["title"], s["date"], s["start"]) for s in found)
            if len(found) > len(best):
                best_src = {k: c[k] for k in ("url", "method", "post", "headers")}
            best = best + new if best else found
    if best:
        _dump(raw_dump_path, all_data)
        # jeśli sesje przyszły z kilku zapytań, nie zapamiętujemy jednego źródła
        src = best_src if len(all_data) == 1 else None
        return finalize(best), src, "dane JSON strony (przeglądarka)"
    sessions = sessions_from_html(rendered) or static
    if sessions:
        _dump(raw_dump_path, {"html_sessions": sessions})
        return finalize(sessions), None, "wyrenderowana strona (HTML)"
    _dump(raw_dump_path, {"captured_urls": [c["url"] for c in captured]})
    raise AgendaError("Nie znalazłem sesji na stronie. Wyślij plik agenda_surowe.json – dopasuję odczyt.")


def _dump(path, data):
    if path:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1, default=str)


def finalize(sessions):
    out, used = [], set()
    for s in sorted(sessions, key=lambda x: (x["date"] or "9999", x["start"] or "99")):
        key = item_key(s.get("raw_id"), s["title"], s["date"])
        base, n = key, 2
        while key in used:
            key = f"{base}-{n}"
            n += 1
        used.add(key)
        s = dict(s)
        s["key"] = key
        s.pop("raw_id", None)
        out.append(s)
    return out


CONTENT_FIELDS = ("title", "date", "start", "end", "description", "room")


def diff(fetched, approved):
    """Porównuje świeżo pobraną agendę z zatwierdzoną."""
    by_key = {i["key"]: i for i in approved}
    draft = []
    for s in fetched:
        old = by_key.get(s["key"])
        d = dict(s)
        if old is None:
            d["change"] = "new"
            d["include"] = True
            d["thumb_file"] = ""
        else:
            changed = [f for f in CONTENT_FIELDS if (old.get(f) or "") != (s.get(f) or "")]
            d["change"] = "changed" if changed else "same"
            d["changed_fields"] = changed
            d["old"] = {f: old.get(f) for f in changed}
            d["include"] = old.get("include", True)
            d["thumb_file"] = old.get("thumb_file", "")
        draft.append(d)
    keys = {s["key"] for s in fetched}
    for old in approved:
        if old["key"] not in keys and not old.get("removed"):
            d = {f: old.get(f) for f in ("key", "title", "date", "start", "end", "room", "category", "description", "thumb_file")}
            d["change"] = "removed"
            d["include"] = False
            draft.append(d)
    return draft
