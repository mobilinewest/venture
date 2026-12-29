# Учёт Mobiline West. © 2025–2026 ООО «Mobiline West». Все права защищены.
# Копирование, распространение и изменение без письменного разрешения правообладателя запрещены (LICENSE.txt).
"""Каталог магазина kss.uz: названия, цены в сумах и маленькие фото.

Берётся открытый список товаров, который сайт отдаёт всем посетителям. Наружу не передаётся ничего,
кроме самого запроса. Всё полученное — чужие данные: читается только с kss.uz, с пределами по размеру.
"""
import hashlib
import io
import json
import os
import re
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

SRC = "KSS.uz"
SITE = "kss.uz"
URL = "https://kss.uz/wp-json/kss/v1/products"
AGENT = "UchetCatalog/1.0"
MAX_LIST = 60_000_000
MAX_ITEMS = 30_000
MAX_IMAGE = 8_000_000
MAX_PHOTOS = 4_000            # чтобы каталог не разросся
IMAGE_SECONDS = 1500          # остальные фото докачаются в следующий раз
THUMB = 96


def ours(url):
    try:
        u = urlsplit(str(url))
        return u.scheme == "https" and u.hostname == SITE and u.port in (None, 443)
    except ValueError:
        return False


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not ours(newurl):
            raise ValueError("сайт перенаправил на чужой адрес")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, limit, timeout=60):
    if not ours(url):
        raise ValueError("адрес не с kss.uz")
    p = urlsplit(url)
    url = urlunsplit((p.scheme, p.netloc, quote(p.path, safe="/%()-_.~"), quote(p.query, safe="=&%"), ""))
    req = urllib.request.Request(url, headers={"User-Agent": AGENT})
    with urllib.request.build_opener(_Stay).open(req, timeout=timeout) as r:
        parts, size, end = [], 0, time.monotonic() + max(timeout * 5, 120)      # весь ответ, а не одна порция
        while size <= limit:
            chunk = r.read1(262_144)
            if not chunk:
                break
            if time.monotonic() > end:
                raise TimeoutError("сайт отдаёт слишком медленно")
            parts.append(chunk)
            size += len(chunk)
    data = b"".join(parts)
    if len(data) > limit:
        raise ValueError("ответ сайта слишком большой")
    return data


def _text(v, limit):
    return re.sub(r"\s+", " ", re.sub(r"[<>\x00-\x1f]", " ", str(v or ""))).strip()[:limit]


def parse(raw):
    data = json.loads(raw)
    if not isinstance(data, list):
        raise ValueError("сайт отдал не список товаров")
    items = []
    for p in data[:MAX_ITEMS]:
        if not isinstance(p, dict):
            continue
        model, title = _text(p.get("name"), 120), _text(p.get("title_ru"), 150)
        name = title or model
        if len(name) < 2:
            continue
        price = p.get("price")
        price = int(price) if isinstance(price, (int, float)) and 0 < price < 1e12 else None
        specs = p.get("specs") if isinstance(p.get("specs"), dict) else {}
        desc = _text("; ".join(f"{k}: {v}" for k, v in specs.items() if isinstance(v, (str, int, float))), 300)
        cat = _text(p.get("categoryName") or p.get("brand"), 60) or "Прочее"
        image = str(p.get("imageUrl") or "")
        items.append({"name": name, "model": model, "price": price, "desc": desc, "cat": cat,
                      "image": image if ours(image) else ""})
    return items


def thumbnail(data):
    from PIL import Image  # noqa: PLC0415
    im = Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP"))
    if im.width * im.height > 40_000_000:
        raise ValueError("картинка слишком большая")
    im = im.convert("RGBA")
    bg = Image.new("RGB", im.size, "white")
    bg.paste(im, mask=im.split()[3])
    bg.thumbnail((THUMB, THUMB))
    out = io.BytesIO()
    bg.save(out, "JPEG", quality=70)
    return out.getvalue()


def sync(folder, get=fetch, pause=0.1, log=print):
    """Обновляет folder/catalog.json. При ошибке прежний файл остаётся. Возвращает числа для отчёта."""
    folder = Path(folder)
    snap, pics = folder / "catalog.json", folder / "img"
    pics.mkdir(parents=True, exist_ok=True)
    items = parse(get(URL, MAX_LIST, 120))
    before = 0
    try:
        before = len(json.loads(snap.read_text(encoding="utf-8"))["items"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    if len(items) < max(100, before // 2):
        raise ValueError(f"сайт отдал только {len(items)} товаров (было {before}) — каталог не изменён")
    end, failed, wanted = time.monotonic() + IMAGE_SECONDS, [], []
    for it in items:
        url = it.pop("image")
        it["pic"] = ""
        if url and it["price"] and len(wanted) < MAX_PHOTOS:      # фото — только к товарам с ценой, иначе каталог раздуется
            wanted.append((it, url, pics / (hashlib.sha256(url.encode()).hexdigest()[:24] + ".jpg")))

    def download(job):
        _, url, f = job
        if f.exists() or time.monotonic() > end or len(failed) >= 100:
            return
        part = f.with_suffix(f".{threading.get_ident()}.part")
        try:
            part.write_bytes(thumbnail(get(url, MAX_IMAGE, 20)))
            os.replace(part, f)                  # оборванная запись не останется «готовым» фото
        except Exception as e:  # noqa: BLE001 — без фото товар всё равно нужен
            failed.append(1)
            log("KSS.uz, фото:", type(e).__name__)
        time.sleep(pause)

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(download, wanted))
    photos = 0
    for it, _, f in wanted:
        if f.exists():
            it["pic"] = f.name
            photos += 1
    tmp = folder / f"catalog.{os.getpid()}.tmp"
    tmp.write_text(json.dumps({"items": items}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, snap)
    return {"count": len(items), "priced": sum(1 for i in items if i["price"]), "photos": photos}
