"""Miniatury: dopasowanie gotowych grafik albo wygenerowanie z tytułem."""
import io
import os
import re

from PIL import Image, ImageDraw, ImageFont

from agenda import slug

EXTS = (".jpg", ".jpeg", ".png", ".webp")
TEMPLATE_NAMES = ("szablon", "template", "tlo", "background")
W, H = 1280, 720
MAX_BYTES = 2 * 1024 * 1024 - 50_000

FONT_CANDIDATES_BOLD = [
    r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\arialbd.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]
FONT_CANDIDATES = [
    r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\arial.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]
MONTHS_PL = ["", "stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca", "sierpnia",
             "września", "października", "listopada", "grudnia"]


def _font(size, bold=True):
    for p in (FONT_CANDIDATES_BOLD if bold else FONT_CANDIDATES):
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def list_graphics(folder):
    if not folder or not os.path.isdir(folder):
        return []
    return sorted(f for f in os.listdir(folder) if f.lower().endswith(EXTS))


def template_file(folder):
    for f in list_graphics(folder):
        if os.path.splitext(f)[0].lower() in TEMPLATE_NAMES:
            return os.path.join(folder, f)
    return None


def auto_match(item, index, files):
    """Dopasowanie po numerze (01_...), kluczu sesji albo nazwie."""
    t = slug(item.get("title", ""))
    for f in files:
        stem = os.path.splitext(f)[0]
        if stem.lower() in TEMPLATE_NAMES:
            continue
        s = slug(stem)
        m = re.match(r"^(\d{1,3})(?:[-_ ]|$)", stem)
        if m and int(m.group(1)) == index + 1:
            return f
        if item.get("key") and slug(item["key"]) in s:
            return f
        name = re.sub(r"^\d+-", "", s)
        if len(name) >= 4 and (name in t or (len(t) >= 4 and t in name)):
            return f
    return ""


def _cover(img):
    img = img.convert("RGB")
    r = max(W / img.width, H / img.height)
    img = img.resize((max(W, round(img.width * r)), max(H, round(img.height * r))), Image.LANCZOS)
    x, y = (img.width - W) // 2, (img.height - H) // 2
    return img.crop((x, y, x + W, y + H))


def _wrap(draw, text, font, width):
    words, lines, cur = text.split(), [], ""
    for w in words:
        test = (cur + " " + w).strip()
        if draw.textlength(test, font=font) <= width:
            cur = test
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def _date_label(item):
    d, s, e = item.get("date") or "", item.get("start") or "", item.get("end") or ""
    lab = ""
    if re.match(r"\d{4}-\d{2}-\d{2}", d):
        y, m, dd = d.split("-")
        lab = f"{int(dd)} {MONTHS_PL[int(m)]} {y}"
    if s:
        lab += ("  ·  " if lab else "") + s + (f"–{e}" if e else "")
    return lab


def generate(item, folder=None, accent="#E5484D"):
    tpl = template_file(folder)
    if tpl:
        img = _cover(Image.open(tpl))
        shade = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(shade).rectangle([0, H * 0.38, W, H], fill=(0, 0, 0, 150))
        img = Image.alpha_composite(img.convert("RGBA"), shade).convert("RGB")
    else:
        img = Image.new("RGB", (W, H), "#101826")
        dr = ImageDraw.Draw(img)
        dr.rectangle([0, 0, W, 10], fill=accent)
        dr.rectangle([0, H - 140, W, H], fill="#0B111C")
    dr = ImageDraw.Draw(img)
    pad = 72
    label = _date_label(item)
    dr.text((pad, 270 if tpl else 80), label.upper(), font=_font(34), fill=accent if not tpl else "#FFFFFF")
    title = item.get("title") or ""
    for size in (84, 74, 64, 56, 48, 42):
        f = _font(size)
        lines = _wrap(dr, title, f, W - 2 * pad)
        if len(lines) <= 3:
            break
    lines = lines[:3]
    y = (330 if tpl else 150)
    for ln in lines:
        dr.text((pad, y), ln, font=f, fill="#FFFFFF")
        y += int(size * 1.18)
    sub = item.get("room") or ""
    sp = item.get("speakers") or []
    if sp:
        sub = (sub + "  ·  " if sub else "") + ", ".join(s.replace(" (moderator)", "") for s in sp[:3]) + (" i inni" if len(sp) > 3 else "")
    if sub:
        sf = _font(30, bold=False)
        while dr.textlength(sub, font=sf) > W - 2 * pad and len(sub) > 10:
            sub = sub[:-4].rstrip() + "…"
        dr.text((pad, H - 92), sub, font=sf, fill="#C9D2E0")
    return img


def thumbnail_bytes(item, folder=None):
    """JPEG ≤ 2 MB, 1280×720 – gotowy do wysłania na YouTube."""
    f = item.get("thumb_file")
    path = os.path.join(folder, f) if (f and folder) else None
    img = _cover(Image.open(path)) if path and os.path.exists(path) else generate(item, folder)
    for q in (92, 85, 78, 70, 60):
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=q)
        if buf.tell() <= MAX_BYTES:
            return buf.getvalue()
    return buf.getvalue()
