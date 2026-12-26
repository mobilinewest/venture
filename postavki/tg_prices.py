# Учёт Mobiline West. © 2025–2026 ООО «Mobiline West». Все права защищены.
# Копирование, распространение и изменение без письменного разрешения правообладателя запрещены (LICENSE.txt).
"""Цены из открытых Telegram-каналов поставщиков и из текста, вставленного вручную.

Канал читается через публичную веб-страницу https://t.me/s/<канал> — без входа в аккаунт и без бота.
Берётся только текст постов: вложенные файлы (Excel, PDF) эта страница не отдаёт, но их названия запоминаются,
чтобы показать пользователю, что в канале вышел новый прайс файлом.
"""
import http.client
import json
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser

CHANNELS = ["darianhikvision", "KAMOLSYSTEMSERVICE", "agecomputer", "darianlaptop", "prosonic_uz"]
PAGES = 15          # не больше стольких страниц канала за раз (около 20 постов на странице)
KEEP_DAYS = 90      # цены старше этого срока в каталог не идут

NUM = r"\d{1,3}(?:[ \u00a0.,]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?"
USD = re.compile(rf"(?:\$\s*(?P<a>{NUM}))|(?:(?P<b>{NUM})\s*(?:\$|usd\b|у\.?\s?е\.?(?![а-я])|y\.?e\.?(?![a-z])))", re.I)
UZS = re.compile(rf"(?P<a>{NUM})\s*(?P<m>млн\.?|mln\.?)?\s*(?:сум\w*|сўм\w*|so['ʻ’`]?m\w*|uzs\b)", re.I)
SPEC = re.compile(r"^\s*(?:[•▪◦‣·]|[A-Za-zА-Яа-яʻ’' ()]{2,25}:(?:\s|$))")
LABEL = re.compile(r"^[\W_]*(?:\d+\s*(?:dona|шт|ta)\b.*|(?:optom|kod|код)\b.*|pri+ce\w*|цена|narx\w*|нарх\w*|price|стоимость|опт\w*|розниц\w*|перечислени\w*|нал\w*)[\W_]*$", re.I)


def number(s):
    s = s.replace("\u00a0", " ").replace(" ", "")
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{1,2})?", s):
        m = re.search(r"[.,](\d{1,2})$", s)
        whole = s[: m.start()] if m else s
        return float(re.sub(r"[.,]", "", whole) + ("." + m.group(1) if m else ""))
    return float(s.replace(",", "."))


def clean_name(s):
    s = re.sub(r"[^\w\s.,/()\[\]+\-\"'«»№%*x×:]", " ", s)          # эмодзи и украшения
    s = re.sub(r"(?i)\b(цена|narxi?|нархи?|pri+ce|стоимость)\b\s*[:\-–—]?\s*$", "", s.strip(" \t-–—:=.•*|,"))
    return re.sub(r"\s+", " ", s).strip(" \t-–—:=.•*|,(")


def parse_prices(text):
    """[(наименование, usd|None, uzs|None)] из текста поста или вставленного списка."""
    out, title, fresh = [], "", True   # fresh — после цены следующая строка начинает новый товар
    for line in str(text or "").splitlines():
        line = re.sub(r"(?i)^\W*(?:nomi|название|наименование|модель|model)\s*:\s*", "", line.strip())
        if not line:
            continue
        u, s = USD.search(line), UZS.search(line)
        if not u and not s:
            name = clean_name(line)
            # название товара для «Цена: 45$» ниже: первая строка поста; характеристики («• …», «Память: …») им не считаем
            if re.search(r"[A-Za-zА-Яа-я]", name) and not SPEC.match(line) and not LABEL.match(name) \
                    and (fresh or not title or (re.search(r"\d", name) and not re.search(r"\d", title))):
                title, fresh = name[:150], False
            continue
        cut = min(m.start() for m in (u, s) if m)
        name = clean_name(line[:cut])
        if len(re.findall(r"[A-Za-zА-Яа-я]", name)) < 3 or LABEL.match(name):
            name = title
        elif title and name != title and len(name.split()) == 1 and not re.search(r"\d", name):
            name = f"{title} ({name})"                                  # «Black 100$» под названием товара
        fresh = True
        if not re.search(r"\d", name) and len(name.split()) > 7:
            continue                                                    # это предложение из рекламы, а не товар
        if len(name) < 3:
            continue
        usd = number(u.group("a") or u.group("b")) if u else None
        uzs = number(s.group("a")) * (1_000_000 if s.group("m") else 1) if s else None
        if usd is not None and not 0.05 <= usd <= 100_000:
            usd = None
        if uzs is not None and not 500 <= uzs <= 5_000_000_000:
            uzs = None
        if usd is not None or uzs is not None:
            out.append((name[:150], usd, uzs))
    return out


class _Posts(HTMLParser):
    """Посты со страницы t.me/s/<канал>: номер, дата, текст, названия файлов."""
    VOID = {"br", "img", "input", "meta", "link", "hr", "source", "wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.posts, self.cur, self.stack = [], None, []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = (a.get("class") or "").split()
        if a.get("data-post"):
            self.cur = {"id": int(a["data-post"].rsplit("/", 1)[-1]), "date": "", "text": "", "files": []}
            self.posts.append(self.cur)
        if tag == "br" and "text" in self.stack:
            self.cur["text"] += "\n"
        if tag == "time" and self.cur and a.get("datetime"):
            self.cur["date"] = a["datetime"][:10]
        if tag in self.VOID:
            return
        kind = ""
        if self.cur:
            if "tgme_widget_message_text" in cls and "js-message_reply_text" not in cls:
                kind = "text"
            elif "tgme_widget_message_document_title" in cls:
                kind = "file"
                self.cur["files"].append("")
        self.stack.append(kind)

    def handle_endtag(self, tag):
        if tag not in self.VOID and self.stack:
            self.stack.pop()

    def handle_data(self, data):
        if "file" in self.stack:
            self.cur["files"][-1] += data
        elif "text" in self.stack:
            self.cur["text"] += data


def parse_page(html):
    p = _Posts()
    p.feed(html)
    return p.posts


def download(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    for attempt in (1, 2, 3):          # t.me иногда обрывает соединение
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode("utf-8", "replace")
        except (urllib.error.HTTPError, ValueError):
            raise
        except (OSError, http.client.HTTPException):
            if attempt == 3:
                raise
            time.sleep(2 * attempt)


def fetch_channel(name, fetch=download, today=None):
    """Свежие посты канала: идём назад страницами, пока не выйдем за KEEP_DAYS."""
    since = ((today or datetime.now(timezone.utc)) - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d")
    posts, before = {}, None
    for _ in range(PAGES):
        page = parse_page(fetch(f"https://t.me/s/{name}" + (f"?before={before}" if before else "")))
        if not page:
            if not posts:
                raise ValueError("у канала нет открытой веб-страницы — пересылайте его прайс-файлы боту или вносите цены вручную")
            break
        for p in page:
            posts[p["id"]] = p
        oldest = min(p["id"] for p in page)
        if oldest == before or oldest <= 1 or min(p["date"] or since for p in page) < since:
            break
        before = oldest
    return [p for p in posts.values() if (p["date"] or since) >= since]


def channel_names(value):
    """Список каналов из настройки: ссылки или имена через пробел, запятую или с новой строки."""
    names = [re.sub(r"^(?:https?://)?(?:t\.me|telegram\.me)/(?:s/)?|^@", "", x.strip()).strip("/")
             for x in re.split(r"[\s,;]+", str(value or "")) if x.strip()]
    return [n for n in names if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{3,31}", n)] or list(CHANNELS)


def merge(rows):
    """Одна цена на позицию источника — из самого нового поста."""
    best = {}
    for r in sorted(rows, key=lambda r: r["date"]):
        best[(r["src"], r["name"].lower())] = r
    return list(best.values())


def update(old, channels, fetch=download, today=None):
    """Новое состояние базы. Если канал не открылся или в нём не нашлось цен, прежние его цены остаются."""
    old = old or {}
    items = [r for r in old.get("items", []) if r.get("manual")]
    state, now = {}, datetime.now().isoformat(timespec="seconds")
    for ch in channels:
        src = "TG " + ch
        prev = [r for r in old.get("items", []) if r["src"] == src]
        try:
            posts = fetch_channel(ch, fetch, today)
            rows = [{"src": src, "name": n, "usd": u, "uzs": s, "date": p["date"], "url": f"https://t.me/{ch}/{p['id']}"}
                    for p in posts for n, u, s in parse_prices(p["text"])]
            files = sorted(({"name": f.strip(), "date": p["date"], "url": f"https://t.me/{ch}/{p['id']}"}
                            for p in posts for f in p["files"] if re.search(r"\.(xlsx?|pdf|csv)\s*$", f, re.I)),
                           key=lambda f: f["date"], reverse=True)[:5]
            rows = merge(rows)
            items += rows or prev
            state[ch] = {"ok": True, "at": now, "posts": len(posts), "count": len(rows), "files": files}
        except Exception as e:  # noqa: BLE001 — один недоступный канал не должен останавливать остальные
            items += prev
            state[ch] = {**(old.get("channels", {}).get(ch) or {}), "ok": False, "at": now, "error": str(e)[:200]}
    return {"items": items, "channels": state, "at": now}


def add_manual(old, source, text):
    """Цены, вставленные руками. Возвращает (новое состояние, сколько позиций распознано)."""
    old = old or {}
    src = "Вручную: " + (re.sub(r"\s+", " ", str(source or "")).strip()[:40] or "прочее")
    day = datetime.now().strftime("%Y-%m-%d")
    rows = [{"src": src, "name": n, "usd": u, "uzs": s, "date": day, "manual": True} for n, u, s in parse_prices(text)]
    return {**old, "items": merge(old.get("items", []) + rows), "at": datetime.now().isoformat(timespec="seconds")}, len(rows)


def katalog_patch(data):
    """JavaScript, который добавляет эти цены в каталог программы (дописывается к katalog.js)."""
    rows = [[r["src"], r["name"], r["usd"], r["uzs"], r["date"]] for r in (data or {}).get("items", [])]
    if not rows:
        return ""
    js = json.dumps(rows, ensure_ascii=False).replace("</", "<\\/")
    return """
;(function(rows){ const K=window.KATALOG=window.KATALOG||{date:'',rate:12500,src:{},cats:[],items:[],imgs:[]};
  const base=String(K.date||'').split('.').reverse().join('-'), fresh=[], older=[];
  rows.sort((a,b)=>b[4].localeCompare(a[4])).forEach(([src,name,usd,uzs,date])=>{ const d=date.split('-').reverse().join('.');
    let c=K.cats.indexOf(src); if(c<0) c=K.cats.push(src)-1; const s=K.src[src]=K.src[src]||{n:src,cnt:0}; s.cnt++;
    (date>=base?fresh:older).push([src,c,name,usd,uzs,'цена от '+d,'',null,d]); });
  /* цены новее прайсов Excel ставим вперёд — при совпадении названия берётся свежая */
  K.items=fresh.concat(K.items,older); })(""" + js + ");\n"
