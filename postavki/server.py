# Учёт Mobiline West. © 2025–2026 ООО «Mobiline West». Все права защищены.
# Копирование, распространение и изменение без письменного разрешения правообладателя запрещены (LICENSE.txt).
"""Сетевой режим для Vzaimoraschety.html.

Запуск:  python server.py  [--port 8090] [--db baza.sqlite] [--log server.log]
Затем на всех компьютерах сети открыть http://<IP этого компьютера>:8090
Основа — стандартная библиотека Python 3. Дополнительно (ставит MobilineUchet-Server-Setup.exe):
  anthropic        — чат-помощник (Claude);
  openpyxl, pillow — автоматическая пересборка каталога из папки с прайсами.
"""
import argparse
import os
import platform
import shutil
import tempfile
import subprocess
import sys
import urllib.request
import urllib.error
import hashlib
import hmac
import secrets
import time
import json
import base64
import io
import re
import socket
import ssl
import sqlite3
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import netsec  # noqa: E402  (HTTPS, имя uchet.local, вход по Face ID)
import tg_prices  # noqa: E402
import kss_prices  # noqa: E402

HERE = Path(__file__).resolve().parent
HTML = HERE / "Vzaimoraschety.html"
KATALOG = HERE / "katalog.js"
CHAT_DIR = HERE / "chat_files"          # файлы из внутреннего чата
CHAT_MAX = 50_000_000
CERT_DIR = HERE / "certs"                # сертификаты HTTPS (создаются сами)
HTTP_PORT, HTTPS_PORT = 8090, 0
STATIC = {"/manifest.webmanifest": "application/manifest+json", "/sw.js": "application/javascript; charset=utf-8", "/normy.js": "application/javascript; charset=utf-8",
          "/icon-180.png": "image/png", "/icon-192.png": "image/png", "/icon-512.png": "image/png"}
CHAL = {}                                 # вызовы WebAuthn: challenge -> (user_id | None, срок)
CHAL_LOCK = threading.Lock()


def chal_put(ch, uid):
    with CHAL_LOCK:
        now = time.time()
        for k in [k for k, v in CHAL.items() if v[1] < now]:
            CHAL.pop(k, None)
        CHAL[ch] = (uid, now + 180)


def chal_take(ch, uid):
    with CHAL_LOCK:
        v = CHAL.pop(str(ch or ""), None)
    return bool(v) and v[1] > time.time() and v[0] == uid
COLLS = {"settings", "suppliers", "customers", "items", "services", "warehouses", "employees", "currencies", "docs", "quotes", "contracts", "estimates"}
# ---------- Права (те же названия, что в программе: Сервис → Пользователи и права) ----------
DOC_TYPES = ["receipt", "return", "payment", "refund", "opening", "service", "sale", "creturn", "cpay", "copening",
             "defect", "writeoff", "transfer", "stockopen"]
REF_COLLS = ["customers", "suppliers", "items", "services", "warehouses", "employees", "currencies", "contracts"]
VIEWS = ["home", "journal", "catalog", "jobs", "debtors", "act:cus", "rep:emp", "rep:sales", "rep:settle", "act:sup", "act:goods", "rep:vat",
         "rep:stock", "rep:move", "kp", "import", "network"]
ALL_PERMS = ([f"view:{v}" for v in VIEWS] + [f"view:ref:{c}" for c in REF_COLLS] + [f"edit:{c}" for c in REF_COLLS] + ["delref"]
             + [f"doc:{t}" for t in DOC_TYPES] + [f"del:{t}" for t in DOC_TYPES] + ["kp:edit", "kp:del", "see:money", "set:prices",
             "set:company", "set:server", "backup", "restore", "ai:use", "ai:act"])
STOCK_DOCS = ["receipt", "return", "defect", "writeoff", "transfer", "stockopen"]
DEFAULT_ROLES = {
    "admin": {"name": "Администратор", "desc": "Всё, включая пользователей и права. Права администратора изменить нельзя", "fixed": True, "perms": []},
    "manager": {"name": "Менеджер", "desc": "Все документы, справочники, отчёты, импорт, каталог и КП",
                "perms": [p for p in ALL_PERMS if p not in ("set:company", "set:server", "restore")]},
    "storekeeper": {"name": "Заведующий складом", "desc": "Приход, возврат поставщику, брак, списание, перемещение, остатки и номенклатура",
                    "perms": ["view:home", "view:journal", "view:catalog", "view:rep:stock", "view:rep:move", "view:ref:items", "view:ref:warehouses",
                              "view:ref:suppliers", "view:ref:services", "view:ref:contracts", "view:act:goods"] + [f"doc:{t}" for t in STOCK_DOCS] + ["edit:items", "edit:warehouses", "ai:use"]},
    "employee": {"name": "Сотрудник", "desc": "Заказ-наряды и журнал работ, покупатели, каталог, КП",
                 "perms": ["view:jobs", "view:catalog", "view:kp", "view:ref:customers", "view:ref:services", "view:ref:items", "doc:service",
                           "edit:customers", "kp:edit", "ai:use", "ai:act"]},
}
# Поля настроек и право, которое нужно, чтобы их менять
SET_FIELDS = {
    "set:company": {"company", "inn", "address", "phone", "bank", "account", "mfo", "oked", "director", "accountant",
                    "vat", "currency", "costNoVat", "stamp", "sign", "logo", "kpQr", "kpInit",
                    "kassaMode", "chequeWidth", "chequeFooter", "wmOn", "wmOpacity", "wmSize"},
    "set:server": {"backupDir", "backupEvery", "backupKeep", "priceDir", "priceChannels", "priceTgAuto", "priceKssAuto", "rateAuto", "rateSrc", "lockMin", "kassaUrl", "kassaAuthHeader", "kassaHasToken", "pubHost"},
    "set:prices": {"catRate", "catRateOwn", "catBankPct", "catMarkup", "kpPrices", "rateLabor", "resPrices", "normMap", "normUser", "resUser", "dxfMap", "normSrc", "normDocs", "smCoef", "smLinks", "kpValid", "kpWarranty", "kpDelivery", "kpPay"},
}
FIELD_PERM = {f: p for p, fs in SET_FIELDS.items() for f in fs}
SESSION_TTL = 14 * 24 * 3600
PREFIX = {"receipt": "ПТ", "return": "ВП", "payment": "ОП", "refund": "ВД", "opening": "НП", "service": "ЗН", "sale": "РН",
          "creturn": "ВК", "cpay": "ПП", "copening": "НД", "defect": "АБ", "writeoff": "РТ", "transfer": "ПМ", "stockopen": "ОТ"}


# ---------- Проверка присылаемых данных ----------
# Номера, даты и коды программа вставляет в страницу — разметка и кавычки в них означают попытку выполнить чужой скрипт.
MIN_PASSWORD = 10
BAD_ID = re.compile(r"[<>\"'&`\\\s]")
BAD_CODE = re.compile(r"[<>\"`]")
SAFE_DATA = re.compile(r"data:[\w.+\-/]{0,120};base64,[A-Za-z0-9+/=\s]*")
SAFE_IMAGE = re.compile(r"data:image/[\w.+\-]{1,30};base64,[A-Za-z0-9+/=\s]*")
CODE_KEYS = {"status", "pay", "dir", "vatMode", "date"}
NUMBER_KEYS = {"qty", "price", "amount", "rate", "vatRate", "priceCash", "priceBank", "salePrice", "minQty"}
IMAGE_KEYS = {"logo", "stamp", "sign"}


CODE_DICTS = {"normUser", "resUser", "resPrices"}
BAD_SHIFR = re.compile(r"""[<>"'`\\]""")


def bad_field(coll, value, key="", depth=0, in_plan=False):
    """Имя первого поля с недопустимым содержимым или None."""
    if depth > 12:
        return key or "?"
    if depth == 1 and coll == "settings" and key in CODE_DICTS and isinstance(value, dict):
        # шифры норм и ресурсов попадают в код кнопок: и ключи словаря, и шифры внутри нормы
        codes = list(value) + [r[0] for n in value.values() if isinstance(n, list) and len(n) > 2 and isinstance(n[2], list)
                               for r in n[2] if isinstance(r, list) and r]
        if any(BAD_SHIFR.search(str(c)) for c in codes):
            return key
    if isinstance(value, dict):
        for k, v in value.items():
            r = bad_field(coll, v, str(k), depth + 1, in_plan or k == "plan")
            if r:
                return r
    elif isinstance(value, list):
        for v in value:
            r = bad_field(coll, v, key, depth + 1, in_plan)
            if r:
                return r
    elif isinstance(value, str) and value:
        if key == "id" or key.endswith("Id"):
            ok = len(value) <= 128 and not BAD_ID.search(value)
        elif key in CODE_KEYS or key.endswith("Date") or (key == "type" and depth == 1):
            ok = len(value) <= 80 and not BAD_CODE.search(value)
        elif key == "n":                       # номер акта подставляется в код кнопок
            ok = bool(re.fullmatch(r"\d{1,9}", value))
        elif (in_plan and key not in ("text", "model", "name")):
            ok = not re.search(r"""[<>"'`]""", value)
        elif key in NUMBER_KEYS or key == "type":        # «10 м» и «19"» в сметах — обычные значения
            ok = not re.search(r"[<>]", value) if key == "type" else not BAD_CODE.search(value)
        elif key == "img":
            ok = not BAD_CODE.search(value) and not re.match(r"\s*(javascript|vbscript)\s*:", value, re.I)
        elif key == "number":
            ok = not re.search(r"[<>]", value)
        elif key == "url" or key.endswith("Url"):
            ok = not re.match(r"\s*(javascript|data|vbscript)\s*:", value, re.I)
        elif key == "file" and coll == "contracts":
            ok = bool(SAFE_DATA.fullmatch(value))
        elif key == "fileExt":
            ok = bool(re.fullmatch(r"\.?\w{0,10}", value))
        elif key in IMAGE_KEYS and coll == "settings":
            ok = bool(SAFE_IMAGE.fullmatch(value))
        else:
            ok = True
        if not ok:
            return key
    return None


# ---------- Что видит роль ----------
MONEY_TYPES = {"payment", "refund", "opening", "cpay", "copening"}          # только деньги, на склад не влияют
MONEY_FIELDS = {"price", "amount", "sum", "total", "fiscalNo", "fiscalSign", "fiscalDev", "fiscalUrl"}
SERVER_SETTINGS = {"backupDir", "priceDir", "priceChannels", "kassaUrl", "kassaAuthHeader"}


def full_reader(P):
    return bool(P & {"backup", "restore"})                                  # копия базы должна быть полной


def without_money(value):
    if isinstance(value, dict):
        return {k: without_money(v) for k, v in value.items() if k not in MONEY_FIELDS}
    if isinstance(value, list):
        return [without_money(v) for v in value]
    return value


def visible(P, coll, obj):
    """Запись такой, какой её можно отдать роли с правами P (None — не отдавать).
    Записи, которые роль может менять, не урезаются: программа присылает их обратно целиком."""
    if full_reader(P):
        return obj
    stub = lambda *keys: {k: obj[k] for k in keys if k in obj}  # noqa: E731
    if coll == "settings":
        return obj if "set:server" in P else {k: v for k, v in obj.items() if k not in SERVER_SETTINGS}
    if coll == "docs":
        t = obj.get("type")
        if "see:money" in P or f"doc:{t}" in P:
            return obj
        return None if t in MONEY_TYPES else without_money(obj)
    if coll == "customers":
        return obj if P & {"view:ref:customers", "edit:customers"} else stub("id", "name", "kind")
    if coll == "suppliers":
        return obj if P & {"view:ref:suppliers", "edit:suppliers", "doc:receipt"} else stub("id", "name")
    if coll == "contracts":
        if P & {"view:ref:contracts", "edit:contracts"}:
            return obj
        return stub("id", "number", "date", "supplierId", "customerId", "partyId", "side", "name", "status")
    if coll in ("quotes", "estimates"):
        return obj if P & {"view:kp", "kp:edit", "kp:del"} else None
    return obj


def doc_scope(P):
    """Типы документов, о которых бот может рассказывать: None — все."""
    if "view:journal" in P or full_reader(P):
        return None
    return {"service"} if "view:jobs" in P else set()


class Store:
    def __init__(self, path):
        self.lock = threading.Lock()
        self.changed = threading.Condition()      # будит ожидающих /api/changes (мгновенная доставка изменений)
        self.path = path
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS obj (coll TEXT, id TEXT, json TEXT, rev INTEGER, deleted INTEGER DEFAULT 0, PRIMARY KEY (coll, id));
            CREATE INDEX IF NOT EXISTS obj_rev ON obj(rev);
            CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
            CREATE TABLE IF NOT EXISTS plan_img (id TEXT PRIMARY KEY, est TEXT, data BLOB, ts REAL);
            CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY, login TEXT UNIQUE COLLATE NOCASE, name TEXT, role TEXT,
                emp_id TEXT, salt TEXT, hash TEXT, active INTEGER DEFAULT 1, created REAL);
            CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, user_id TEXT, expires REAL);
            CREATE TABLE IF NOT EXISTS chat (id INTEGER PRIMARY KEY AUTOINCREMENT, room TEXT, user_id TEXT, text TEXT,
                file TEXT, fname TEXT, fsize INTEGER, ftype TEXT, ts REAL, deleted INTEGER DEFAULT 0);
            CREATE INDEX IF NOT EXISTS chat_room ON chat(room, id);
            CREATE TABLE IF NOT EXISTS passkeys (id TEXT PRIMARY KEY, user_id TEXT, data TEXT, name TEXT, created REAL, used REAL);
        """)
        self.db.commit()
        self.cur_rev = self.rev()
        r = self.db.execute("SELECT v FROM meta WHERE k='catalog'").fetchone()
        self.kat_ver = (json.loads(r[0]) or {}).get("ver", 0) if r else 0
        self.chat_ver = 1                  # растёт при каждом событии чата (новое сообщение или удаление)
        self.chat_dels = []                # [(версия, id удалённого сообщения)] — последние удаления

    def rev(self):
        row = self.db.execute("SELECT MAX(rev) FROM obj").fetchone()
        return row[0] or 0

    def all(self):
        with self.lock:
            data = {c: [] for c in COLLS}
            for coll, js in self.db.execute("SELECT coll, json FROM obj WHERE deleted=0"):
                data.setdefault(coll, []).append(json.loads(js))
            return {"rev": self.rev(), "data": data}

    @staticmethod
    def for_role(res, P):
        """Убирает из ответа /api/all и /api/changes то, что роли видеть не положено."""
        if "data" in res:
            res["data"] = {c: [v for v in (visible(P, c, o) for o in L) if v is not None] for c, L in res["data"].items()}
        else:
            puts = ((p["coll"], visible(P, p["coll"], p["obj"])) for p in res["puts"])
            res["puts"] = [{"coll": c, "obj": o} for c, o in puts if o is not None]
        return res

    def notify(self):
        with self.changed:
            self.changed.notify_all()

    def changes(self, since, wait=0):
        """Изменения после ревизии since. wait>0 — «долгий опрос»: ждём до wait секунд, пока что-то не изменится."""
        if wait > 0 and self.cur_rev <= since:
            kat, uv, cv = self.kat_ver, getattr(self, "users_ver", 0), self.chat_ver
            with self.changed:
                self.changed.wait_for(lambda: self.cur_rev > since or self.kat_ver != kat or getattr(self, "users_ver", 0) != uv
                                      or self.chat_ver != cv, timeout=wait)
        with self.lock:
            puts, dels = [], []
            for coll, oid, js, deleted in self.db.execute("SELECT coll, id, json, deleted FROM obj WHERE rev > ? ORDER BY rev", (since,)):
                if deleted:
                    dels.append({"coll": coll, "id": oid})
                else:
                    puts.append({"coll": coll, "obj": json.loads(js)})
            return {"rev": self.rev(), "puts": puts, "dels": dels}

    def _next_number(self, dtype):
        n = 0
        for (js,) in self.db.execute("SELECT json FROM obj WHERE coll='docs' AND deleted=0"):
            d = json.loads(js)
            if d.get("type") == dtype:
                m = re.search(r"(\d+)\s*$", d.get("number") or "")
                if m:
                    n = max(n, int(m.group(1)))
        return f"{PREFIX.get(dtype, 'ДК')}-{n + 1:05d}"

    def _get(self, coll, oid):
        row = self.db.execute("SELECT json FROM obj WHERE coll=? AND id=? AND deleted=0", (coll, oid)).fetchone()
        return json.loads(row[0]) if row else None

    # ---------- роли ----------
    def roles(self):
        saved = self.meta("roles", None) or {}
        out = json.loads(json.dumps(DEFAULT_ROLES))
        for k, r in saved.items():
            if k == "admin" or not isinstance(r, dict) or not isinstance(r.get("perms"), list):
                continue
            out[k] = {"name": str(r.get("name") or k)[:60], "desc": str(r.get("desc") or "")[:300],
                      "perms": [p for p in r["perms"] if p in ALL_PERMS]}
        return out

    def perms(self, role):
        return set(ALL_PERMS) if role == "admin" else set(self.roles().get(role, {}).get("perms", []))

    def allowed_put(self, role, coll, obj, perms=None):
        """Права на запись проверяются здесь, на сервере, по таблице прав ролей."""
        if role == "admin":
            return obj
        P = perms if perms is not None else self.perms(role)
        if coll == "settings":
            old = self._get("settings", "main") or {}
            if not full_reader(P) and "set:server" not in P:        # скрытых полей у роли нет — это не изменение
                obj = {**obj, **{k: old[k] for k in SERVER_SETTINGS if k in old and k not in obj}}
            merged = dict(old)
            for k in set(obj) | set(old):
                if k == "id":
                    continue
                need = FIELD_PERM.get(k)
                allowed = (need in P) if need else bool(P & {"set:prices", "set:company", "set:server", "backup", "restore"})
                if obj.get(k) != old.get(k):
                    if not allowed:
                        return None
                    if k in obj: merged[k] = obj[k]
                    else: merged.pop(k, None)
            merged["id"] = "main"
            return merged
        if coll in REF_COLLS:
            return obj if f"edit:{coll}" in P else None
        if coll in ("quotes", "estimates"):
            return obj if "kp:edit" in P else None
        if coll == "docs":
            old = self._get("docs", str(obj.get("id")))
            if f"doc:{obj.get('type')}" in P and (old is None or f"doc:{old.get('type')}" in P):
                return obj
        return None

    def allowed_del(self, role, coll, oid, perms=None):
        if role == "admin":
            return coll != "settings"
        P = perms if perms is not None else self.perms(role)
        if coll == "docs":
            old = self._get("docs", oid)
            return old is None or f"del:{old.get('type')}" in P
        if coll in ("quotes", "estimates"):
            return "kp:del" in P
        if coll in REF_COLLS:
            return "delref" in P
        return False

    # листы чертежей лежат отдельно от смет, чтобы каждое сохранение не пересылало картинки
    def plan_add(self, est, data):
        with self.lock:
            if not self._get("estimates", est):
                return ""
            one = self.db.execute("SELECT COALESCE(SUM(LENGTH(data)),0) FROM plan_img WHERE est=?", (est,)).fetchone()[0]
            if one + len(data) > PLAN_PER_EST:
                return None
            used = self.db.execute("SELECT COALESCE(SUM(LENGTH(data)),0) FROM plan_img").fetchone()[0]
            if used + len(data) > PLAN_QUOTA:
                return None
            pid = "pl" + secrets.token_hex(12)
            self.db.execute("INSERT INTO plan_img (id, est, data, ts) VALUES (?,?,?,?)", (pid, est, data, time.time()))
            self.db.commit()
            return pid

    def plan_get(self, pid):
        with self.lock:
            r = self.db.execute("SELECT data FROM plan_img WHERE id=?", (pid,)).fetchone()
            return bytes(r[0]) if r else None

    def plan_del(self, pid):
        with self.lock:
            self.db.execute("DELETE FROM plan_img WHERE id=?", (pid,))
            self.db.commit()

    def sync(self, puts, dels, role="admin"):
        fixes, rejected = [], []
        perms = self.perms(role) if role != "admin" else None
        with self.lock, self.db:               # ошибка на середине пакета откатывается, пока замок ещё наш
            rev = self.rev()
            for p in puts:
                coll, obj = p.get("coll"), p.get("obj") or {}
                oid = str(obj.get("id") or "")
                if coll not in COLLS or not oid:
                    continue
                field = bad_field(coll, obj)
                if field:
                    rejected.append({"coll": coll, "id": oid[:128], "why": f"недопустимые символы в поле «{field[:40]}»"})
                    continue
                obj = self.allowed_put(role, coll, obj, perms)
                if obj is None:
                    rejected.append({"coll": coll, "id": oid})
                    continue
                if coll == "docs":
                    exists = self.db.execute("SELECT 1 FROM obj WHERE coll='docs' AND id=? AND deleted=0", (oid,)).fetchone()
                    if exists:      # повтор после потерянного ответа: не возвращать номер, который уже отдан другому
                        old = self._get("docs", oid) or {}
                        if old.get("number") != obj.get("number") and any(
                                (d := json.loads(js)).get("type") == obj.get("type") and d.get("number") == obj.get("number")
                                for (js,) in self.db.execute("SELECT json FROM obj WHERE coll='docs' AND deleted=0 AND id<>?", (oid,))):
                            obj["number"] = old.get("number")
                            fixes.append({"id": oid, "number": obj["number"]})
                    if not exists:  # новый документ: номер не должен совпадать с чужим
                        for (js,) in self.db.execute("SELECT json FROM obj WHERE coll='docs' AND deleted=0 AND id<>?", (oid,)):
                            d = json.loads(js)
                            if d.get("type") == obj.get("type") and d.get("number") == obj.get("number"):
                                obj["number"] = self._next_number(obj.get("type"))
                                fixes.append({"id": oid, "number": obj["number"]})
                                break
                rev += 1
                self.db.execute("INSERT OR REPLACE INTO obj (coll, id, json, rev, deleted) VALUES (?,?,?,?,0)",
                                (coll, oid, json.dumps(obj, ensure_ascii=False), rev))
            for d in dels:
                if d.get("coll") in COLLS:
                    if not self.allowed_del(role, d.get("coll"), str(d.get("id")), perms):
                        rejected.append({"coll": d.get("coll"), "id": d.get("id")})
                        continue
                    cur = self.db.execute("UPDATE obj SET deleted=1, rev=? WHERE coll=? AND id=?", (rev + 1, d["coll"], str(d.get("id"))))
                    if cur.rowcount:
                        rev += 1
                    if d["coll"] == "estimates":
                        self.db.execute("DELETE FROM plan_img WHERE est=?", (str(d.get("id"))[:64],))
            self.db.commit()
            self.cur_rev = rev
        self.notify()
        return {"rev": rev, "fixes": fixes, "rejected": rejected}

    # ---------- внутренний чат ----------
    @staticmethod
    def chat_room_ok(room, uid):
        if room == "all":
            return True
        m = re.fullmatch(r"dm:([\w]+):([\w]+)", room or "")
        return bool(m) and uid in (m.group(1), m.group(2))

    def chat_rooms_sql(self, uid):
        return "(room='all' OR room LIKE ? OR room LIKE ?)", (f"dm:{uid}:%", f"dm:%:{uid}")

    def chat_add(self, room, uid, text="", file=None):
        f = file or {}
        with self.lock:
            cur = self.db.execute("INSERT INTO chat (room, user_id, text, file, fname, fsize, ftype, ts) VALUES (?,?,?,?,?,?,?,?)",
                                  (room, uid, text, f.get("id"), f.get("name"), f.get("size"), f.get("type"), time.time()))
            self.db.commit()
            self.chat_ver += 1
        self.notify()
        return cur.lastrowid

    def chat_list(self, uid, after=0, room=None, before=None, limit=200):
        cond, args = self.chat_rooms_sql(uid)
        sql = f"SELECT id, room, user_id, text, file, fname, fsize, ftype, ts, deleted FROM chat WHERE {cond}"
        args = list(args)
        if room:
            sql += " AND room=?"; args.append(room)
        if after:
            sql += " AND id>?"; args.append(after)
        if before:
            sql += " AND id<?"; args.append(before)
        sql += " ORDER BY id DESC LIMIT ?"; args.append(limit)
        with self.lock:
            rows = self.db.execute(sql, args).fetchall()
        out = []
        for i, room_, u, t, fid, fn, fs, ft, ts, dl in reversed(rows):
            m = {"id": i, "room": room_, "user": u, "ts": ts}
            if dl:
                m["deleted"] = True
            else:
                m["text"] = t or ""
                if fid: m["file"] = {"id": fid, "name": fn, "size": fs, "type": ft}
            out.append(m)
        return out

    def chat_file(self, fid):
        with self.lock:
            return self.db.execute("SELECT room, fname, ftype FROM chat WHERE file=? AND deleted=0", (fid,)).fetchone()

    def chat_delete(self, mid, me):
        with self.lock:
            r = self.db.execute("SELECT user_id, file FROM chat WHERE id=?", (mid,)).fetchone()
            if not r:
                return "Сообщение не найдено"
            if r[0] != me["id"] and me["role"] != "admin":
                return "Удалить можно только своё сообщение"
            self.db.execute("UPDATE chat SET deleted=1, text='', file=NULL WHERE id=?", (mid,))
            self.db.commit()
        if r[1]:
            try: (CHAT_DIR / r[1]).unlink()
            except OSError: pass
        self.chat_ver += 1
        self.chat_dels = (self.chat_dels + [(self.chat_ver, mid)])[-500:]
        self.notify()
        return None

    # ---------- служебные значения (не синхронизируются с программами) ----------
    def meta(self, k, default=None):
        with self.lock:
            r = self.db.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
        return json.loads(r[0]) if r else default

    def set_meta(self, k, v):
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO meta (k, v) VALUES (?,?)", (k, json.dumps(v, ensure_ascii=False)))
            self.db.commit()

    def settings(self):
        with self.lock:
            return self._get("settings", "main") or {}

    def export(self):
        """Полная копия в том же формате, что «Сохранить копию в файл» в программе (без паролей)."""
        d = self.all()["data"]
        out = {"ver": 2, "settings": next((x for x in d.get("settings", []) if x.get("id") == "main"), {})}
        out["settings"] = {k: v for k, v in out["settings"].items() if k != "id"}
        for c in COLLS - {"settings"}:
            out[c] = d.get(c, [])
        out["savedAt"] = datetime.now().isoformat(timespec="seconds")
        return out

    # ---------- пользователи и сессии ----------
    @staticmethod
    def hash_pw(pw, salt):
        return hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), bytes.fromhex(salt), 200_000).hex()

    def has_users(self):
        return self.db.execute("SELECT COUNT(*) FROM users").fetchone()[0] > 0

    def _user_row(self, r):
        return {"id": r[0], "login": r[1], "name": r[2], "role": r[3], "empId": r[4] or "", "active": bool(r[5])}

    def save_roles(self, roles):
        if not isinstance(roles, dict):
            return "Неверные данные"
        clean = {}
        for k, r in roles.items():
            if k == "admin" or not isinstance(r, dict):
                continue
            if not re.fullmatch(r"[A-Za-z0-9_]{2,40}", k):
                return "Неверный код роли"
            clean[k] = {"name": str(r.get("name") or k).strip()[:60], "desc": str(r.get("desc") or "")[:300],
                        "perms": [p for p in (r.get("perms") or []) if p in ALL_PERMS]}
        with self.lock:
            used = {row[0] for row in self.db.execute("SELECT DISTINCT role FROM users")}
        missing = [u for u in used if u != "admin" and u not in clean]
        if missing:
            return "Есть пользователи с удаляемой ролью — сначала смените им роль"
        self.set_meta("roles", clean)
        self.users_ver = getattr(self, "users_ver", 0) + 1
        self.notify()
        return None

    def users(self):
        with self.lock:
            return [self._user_row(r) for r in self.db.execute("SELECT id, login, name, role, emp_id, active FROM users ORDER BY login")]

    def save_user(self, u, me_id=None, keep=None):
        login = str(u.get("login") or "").strip()
        role = u.get("role")
        if not re.fullmatch(r"[\w.\-@]{2,40}", login):
            return "Логин: 2–40 символов (буквы, цифры, точка, дефис)"
        if role not in self.roles():
            return "Неизвестная роль"
        pw = u.get("password") or ""
        if pw and len(pw) < MIN_PASSWORD:
            return f"Пароль — не короче {MIN_PASSWORD} символов"
        reset = None
        with self.lock:
            uid = u.get("id")
            other = self.db.execute("SELECT id FROM users WHERE login=? COLLATE NOCASE", (login,)).fetchone()
            if other and other[0] != uid:
                return "Такой логин уже есть"
            if uid:
                old = self.db.execute("SELECT role, active FROM users WHERE id=?", (uid,)).fetchone()
                if not old:
                    return "Пользователь не найден"
                active = 1 if u.get("active", True) else 0
                if old[0] == "admin" and (role != "admin" or not active):
                    n = self.db.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND active=1").fetchone()[0]
                    if n <= 1:
                        return "Нельзя убрать последнего администратора"
                if uid == me_id and not active:
                    return "Нельзя отключить самого себя"
                self.db.execute("UPDATE users SET login=?, name=?, role=?, emp_id=?, active=? WHERE id=?",
                                (login, u.get("name") or login, role, u.get("empId") or "", active, uid))
                if pw:
                    salt = secrets.token_hex(16)
                    self.db.execute("UPDATE users SET salt=?, hash=? WHERE id=?", (salt, self.hash_pw(pw, salt), uid))
                if not active or pw:
                    self.db.execute("DELETE FROM sessions WHERE user_id=? AND token<>?", (uid, (keep if uid == me_id else None) or ""))
                if pw and uid != me_id:                       # сброс пароля администратором отзывает и остальные входы
                    self.db.execute("DELETE FROM passkeys WHERE user_id=?", (uid,))
                    reset = uid
            else:
                if not pw:
                    return f"Пароль — не короче {MIN_PASSWORD} символов"
                uid = secrets.token_hex(8); salt = secrets.token_hex(16)
                self.db.execute("INSERT INTO users (id, login, name, role, emp_id, salt, hash, active, created) VALUES (?,?,?,?,?,?,?,1,?)",
                                (uid, login, u.get("name") or login, role, u.get("empId") or "", salt, self.hash_pw(pw, salt), time.time()))
            self.db.commit()
        if reset:
            self.set_meta("tg_links", {k: v for k, v in (self.meta("tg_links", {}) or {}).items() if v.get("uid") != reset})
        return None

    def delete_user(self, uid, me_id):
        with self.lock:
            r = self.db.execute("SELECT role FROM users WHERE id=?", (uid,)).fetchone()
            if not r: return "Пользователь не найден"
            if uid == me_id: return "Нельзя удалить самого себя"
            if r[0] == "admin" and self.db.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND active=1").fetchone()[0] <= 1:
                return "Нельзя удалить последнего администратора"
            self.db.execute("DELETE FROM users WHERE id=?", (uid,))
            self.db.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
            self.db.execute("DELETE FROM passkeys WHERE user_id=?", (uid,))
            self.db.commit()
        return None

    def check_login(self, login, pw):
        with self.lock:
            r = self.db.execute("SELECT id, salt, hash, active FROM users WHERE login=? COLLATE NOCASE", (str(login).strip(),)).fetchone()
        if not r or not r[3]:
            self.hash_pw(pw or "x", "00" * 16)  # одинаковое время ответа
            return None
        return r[0] if hmac.compare_digest(self.hash_pw(pw or "", r[1]), r[2]) else None

    def new_session(self, uid):
        tok = secrets.token_urlsafe(32)
        with self.lock:
            now = time.time()
            self.db.execute("DELETE FROM sessions WHERE expires < ?", (now,))
            self.db.execute("INSERT INTO sessions (token, user_id, expires) VALUES (?,?,?)", (tok, uid, now + SESSION_TTL))
            self.db.commit()
        return tok

    def session_user(self, tok):
        if not tok: return None
        with self.lock:
            r = self.db.execute("""SELECT u.id, u.login, u.name, u.role, u.emp_id, u.active FROM sessions s JOIN users u ON u.id=s.user_id
                                   WHERE s.token=? AND s.expires>? AND u.active=1""", (tok, time.time())).fetchone()
        return self._user_row(r) if r else None

    # ---------- ключи входа по Face ID / Windows Hello ----------
    def pk_add(self, uid, key, name):
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO passkeys (id, user_id, data, name, created, used) VALUES (?,?,?,?,?,NULL)",
                            (key["id"], uid, json.dumps(key), name[:80], time.time()))
            self.db.commit()

    def pk_list(self, uid=None):
        with self.lock:
            q = "SELECT p.id, p.user_id, p.data, p.name, p.created, p.used, u.login, u.active FROM passkeys p JOIN users u ON u.id=p.user_id"
            rows = self.db.execute(q + (" WHERE p.user_id=?" if uid else ""), (uid,) if uid else ()).fetchall()
        return [{"id": r[0], "user": r[1], "key": json.loads(r[2]), "name": r[3], "created": r[4], "used": r[5], "login": r[6], "active": r[7]} for r in rows]

    def pk_get(self, cid):
        return next((k for k in self.pk_list() if k["id"] == cid), None)

    def pk_used(self, cid, count):
        with self.lock:
            r = self.db.execute("SELECT data FROM passkeys WHERE id=?", (cid,)).fetchone()
            if r:
                d = json.loads(r[0]); d["count"] = count
                self.db.execute("UPDATE passkeys SET data=?, used=? WHERE id=?", (json.dumps(d), time.time(), cid)); self.db.commit()

    def pk_delete(self, cid, uid, admin=False):
        with self.lock:
            n = self.db.execute("DELETE FROM passkeys WHERE id=?" + ("" if admin else " AND user_id=?"), (cid,) if admin else (cid, uid)).rowcount
            self.db.commit()
        return n

    def end_session(self, tok):
        with self.lock:
            self.db.execute("DELETE FROM sessions WHERE token=?", (tok,)); self.db.commit()

    def set_password(self, uid, old, new, keep=""):
        with self.lock:
            r = self.db.execute("SELECT salt, hash FROM users WHERE id=?", (uid,)).fetchone()
        if not r or not hmac.compare_digest(self.hash_pw(old or "", r[0]), r[1]): return "Старый пароль неверен"
        if len(new or "") < MIN_PASSWORD: return f"Новый пароль — не короче {MIN_PASSWORD} символов"
        salt = secrets.token_hex(16)
        with self.lock:
            self.db.execute("UPDATE users SET salt=?, hash=? WHERE id=?", (salt, self.hash_pw(new, salt), uid))
            self.db.execute("DELETE FROM sessions WHERE user_id=? AND token<>?", (uid, keep))
            self.db.commit()
        return None

    def session_age(self, tok):
        with self.lock:
            r = self.db.execute("SELECT expires FROM sessions WHERE token=?", (tok,)).fetchone()
        return time.time() - (r[0] - SESSION_TTL) if r else 1e12



# ======================= Фоновые службы =======================
def log(*a):
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}]", *a, flush=True)


def num(v, default=0.0):
    try:
        return float(str(v).replace(",", ".").replace(" ", ""))
    except (TypeError, ValueError):
        return default


def resolve_dir(path):
    p = Path(os.path.expandvars(os.path.expanduser(str(path).strip().strip('"'))))
    return p if p.is_absolute() else HERE / p


def backup_now(store, reason="по расписанию"):
    """Сохраняет копию базы в папку из настроек: JSON (открывается в программе) и раз в сутки — файл SQLite."""
    st = store.settings()
    if not str(st.get("backupDir") or "").strip():
        return "Папка для автосохранения не указана"
    try:
        d = resolve_dir(st["backupDir"]); d.mkdir(parents=True, exist_ok=True)
        now = datetime.now()
        f = d / f"uchet_{now:%Y-%m-%d_%H-%M}.json"
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(store.export(), ensure_ascii=False), encoding="utf-8")
        tmp.replace(f)
        day = d / f"baza_{now:%Y-%m-%d}.sqlite"
        if not day.exists():                       # полная копия файла базы (с пользователями) раз в сутки
            with store.lock:
                dst = sqlite3.connect(str(day)); store.db.backup(dst); dst.close()
        keep = num(st.get("backupKeep"), 30) or 30
        limit = time.time() - keep * 86400
        for old in list(d.glob("uchet_*.json")) + list(d.glob("baza_*.sqlite")):
            if old.stat().st_mtime < limit:
                old.unlink(missing_ok=True)
        store.set_meta("backup", {"ok": True, "at": now.isoformat(timespec="seconds"), "file": str(f), "rev": store.cur_rev, "why": reason})
        log("Резервная копия:", f)
        return None
    except Exception as e:  # noqa: BLE001 — сообщение покажем администратору
        store.set_meta("backup", {"ok": False, "at": datetime.now().isoformat(timespec="seconds"), "error": str(e)})
        log("Ошибка резервной копии:", e)
        return f"Не удалось сохранить копию: {e}"


def backup_loop(store):
    while True:
        time.sleep(60)
        try:
            st = store.settings()
            if not str(st.get("backupDir") or "").strip():
                continue
            every = max(0.25, num(st.get("backupEvery"), 1) or 1) * 3600
            b = store.meta("backup", {}) or {}
            last = datetime.fromisoformat(b["at"]).timestamp() if b.get("at") else 0
            if time.time() - last >= every and (b.get("rev") != store.cur_rev or not b.get("ok")):
                backup_now(store)
        except Exception as e:  # noqa: BLE001
            log("backup_loop:", e)


CBU_URL = "https://cbu.uz/ru/arkhiv-kursov-valyut/json/"


VK_URL = "https://valyutalarkursi.uz/ru/"
RATE_RANGE = {"USD": (5000, 40000), "EUR": (5000, 45000), "RUB": (50, 500)}
RATE_NAMES = {"USD": ("USD", "Доллар США", "доллар"), "EUR": ("EUR", "Евро"), "RUB": ("RUB", "Российский рубль", "рубль")}


def parse_rates_html(html):
    """Курсы со страницы сайта: текст без тегов, первое правдоподобное число после «USD» / «Доллар США»."""
    import html as H
    import re
    t = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", html)
    t = H.unescape(re.sub(r"<[^>]+>", " ", t))
    t = re.sub(r"[\s\u00a0\u202f]+", " ", t)
    out, found = {}, {}
    for code, names in RATE_NAMES.items():
        lo, hi = RATE_RANGE[code]
        for name in names:
            for m in re.finditer(re.escape(name), t, re.I):
                seg = t[m.end():m.end() + 300]
                nums = []
                for x in re.findall(r"\d{1,3}(?:[ ,]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?", seg):
                    v = x.replace(" ", "")
                    v = v.replace(",", "") if re.search(r",\d{3}(\D|$)", v) else v.replace(",", ".")
                    v = num(v)
                    if lo <= v <= hi:
                        nums.append(v)
                if nums:
                    out[code], found[code] = nums[0], nums[:4]
                    break
            if code in out:
                break
    return out, found


def fetch_rates(src):
    if src == "vk":
        req = urllib.request.Request(VK_URL, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Accept-Language": "ru"})
        with urllib.request.urlopen(req, timeout=20) as r:
            html = r.read().decode("utf-8", "replace")
        rates, found = parse_rates_html(html)
        if not rates.get("USD"):
            raise ValueError("на странице valyutalarkursi.uz не найден курс USD")
        return rates, datetime.now().strftime("%d.%m.%Y"), "valyutalarkursi.uz (найдено USD: " + ", ".join(f"{x:g}" for x in found.get("USD", [])) + ")"
    req = urllib.request.Request(CBU_URL, headers={"User-Agent": "uchet-server"})
    with urllib.request.urlopen(req, timeout=20) as r:
        data = json.loads(r.read().decode("utf-8"))
    rates = {str(x.get("Ccy", "")).upper(): num(x.get("Rate")) / (num(x.get("Nominal"), 1) or 1) for x in data if x.get("Ccy")}
    return rates, next((x.get("Date") for x in data if x.get("Date")), ""), "ЦБ Узбекистана (cbu.uz)"


def update_rates(store):
    """Курсы (ЦБ или valyutalarkursi.uz): обновляет справочник «Валюты» и курс USD для каталога."""
    try:
        src = str((store.settings() or {}).get("rateSrc") or "cbu")
        try:
            rates, date, srcname = fetch_rates(src)
        except Exception as e:  # noqa: BLE001
            if src == "cbu":
                raise
            log("Курс с valyutalarkursi.uz не получен:", e)
            rates, date, srcname = fetch_rates("cbu")
            srcname += f" — сайт valyutalarkursi.uz не ответил ({e})"
        if not rates:
            raise ValueError("пустой ответ")
        puts = []
        for coll, js in store.all()["data"].items():
            if coll != "currencies":
                continue
            for c in js:
                code = str(c.get("name", "")).strip().upper()[:3]
                if code in rates and abs(num(c.get("rate")) - rates[code]) > 1e-6:
                    puts.append({"coll": "currencies", "obj": {**c, "rate": round(rates[code], 2), "rateDate": date}})
        st = store.settings()
        if st and st.get("rateAuto", True) is not False and rates.get("USD") and abs(num(st.get("catRate")) - rates["USD"]) > 0.005:
            puts.append({"coll": "settings", "obj": {**st, "id": "main", "catRate": round(rates["USD"], 2)}})
        if puts:
            store.sync(puts, [], "admin")
        store.set_meta("rates", {"ok": True, "at": datetime.now().isoformat(timespec="seconds"), "date": date,
                                 "USD": rates.get("USD"), "EUR": rates.get("EUR"), "RUB": rates.get("RUB"), "src": srcname})
        log(f"Курсы ЦБ на {date}: USD {rates.get('USD')}")
    except Exception as e:  # noqa: BLE001
        store.set_meta("rates", {"ok": False, "at": datetime.now().isoformat(timespec="seconds"), "error": str(e)})
        log("Курсы ЦБ не получены:", e)


def rates_loop(store):
    time.sleep(5)
    while True:
        update_rates(store)
        time.sleep(6 * 3600)


def price_dir(store):
    """Папка прайсов: из настроек, а пока не указана — «prices» рядом с базой."""
    set_ = str(store.settings().get("priceDir") or "").strip()
    return resolve_dir(set_) if set_ else Path(store.path).resolve().parent / "prices"


CATALOG_LOCK = threading.Lock()


def xls_convert(data):
    """.xls → .xlsx в отдельном процессе с пределом памяти и времени."""
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "price.xls"
        p.write_bytes(data)
        code, res = _pdf_process("price", str(p), {}, 120)
    if code != 200:
        raise ValueError("файл .xls не читается: " + str(res.get("error", "") if code in (500, 501) else "повреждён или слишком большой"))
    if res.get("cut"):
        raise ValueError("прайс слишком большой и прочитался бы не полностью: " + "; ".join(res["cut"][:3]))
    return base64.b64decode(res["data"])


def rebuild_catalog(store, force=False):
    with CATALOG_LOCK:
        return _rebuild_catalog(store, force)


def _rebuild_catalog(store, force=False):
    """Пересобирает katalog.js, если в папке прайсов появились или изменились файлы Excel."""
    try:
        d = price_dir(store)
        snap = kss_dir(store) / "catalog.json"                          # каталог, скачанный с kss.uz
        snap = snap if snap.exists() else None
        if not snap and not str(store.settings().get("priceDir") or "").strip() and not any(d.glob("*.xls*")):
            return "Папка прайсов не указана"
        files = sorted(f for f in d.glob("*.xls*") if not f.name.startswith("~$"))
        was_folder = set((store.meta("catalog", {}) or {}).get("folder") or []) - {"KSS.uz"}
        if not files and (not snap or was_folder):      # папка отключилась или опустела — прежних поставщиков не теряем
            raise FileNotFoundError(f"в папке {d} нет файлов Excel")
        sig = ";".join(f"{f.name}:{f.stat().st_mtime:.0f}:{f.stat().st_size}" for f in files + ([snap] if snap else []))
        info = store.meta("catalog", {}) or {}
        kat = KATALOG
        stamp = f"{kat.stat().st_size}" if kat.exists() else ""      # после обновления программы файл каталога другой
        if not force and info.get("sig") == sig and info.get("ok") and info.get("out") == stamp:
            return None
        sys.path.insert(0, str(HERE))
        import katalog_build  # noqa: PLC0415 — нужен только для пересборки (openpyxl, pillow)
        saved = Path(store.path).resolve().parent / "katalog.saved.js"    # рядом с базой: обновление программы его не трогает
        folder = sorted({katalog_build.source_name(str(f)) for f in files} | ({"KSS.uz"} if snap else set()))
        dropped = sorted((set(info.get("dropped") or []) | set(info.get("folder") or [])) - set(folder))   # файл убрали — поставщик убран
        skipped = []
        with tempfile.TemporaryDirectory() as tmp:
            ready = []
            for i, f in enumerate(files):
                head = f.read_bytes()[:4]
                try:
                    if head == b"\xd0\xcf\x11\xe0" or (head[:2] == b"PK" and f.suffix.lower() == ".xls"):
                        data = f.read_bytes()
                        out = Path(tmp) / str(i)
                        out.mkdir()
                        out /= f.stem + ".xlsx"
                        out.write_bytes(data if head[:2] == b"PK" else xls_convert(data))
                        f = out
                    ready.append(str(f))
                except ValueError as e:
                    skipped.append(f"{f.name}: {e}")
                    log("Каталог: пропущен", f.name, e)
            katalog_build.build(ready, str(kat), keep=(str(kat), str(saved)), drop=set(dropped), snapshot=str(snap) if snap else None)
        shutil.copyfile(kat, saved)
        store.set_meta("catalog", {"ok": True, "sig": sig, "out": f"{kat.stat().st_size}", "at": datetime.now().isoformat(timespec="seconds"),
                                   "files": [f.name for f in files], "folder": folder, "dropped": dropped, "skipped": skipped, "ver": int(time.time())})
        store.kat_ver = int(time.time())
        store.notify()
        log("Каталог пересобран из", len(files), "файлов")
        return None
    except ImportError as e:
        err = f"не установлены openpyxl/pillow ({e}). Выполните: pip install openpyxl pillow"
    except Exception as e:  # noqa: BLE001
        err = str(e)
    store.set_meta("catalog", {**(store.meta("catalog", {}) or {}), "ok": False, "error": err, "at": datetime.now().isoformat(timespec="seconds")})
    log("Каталог:", err)
    return err


def prices_loop(store):
    while True:
        time.sleep(300)
        try:
            if str(store.settings().get("priceDir") or "").strip() or price_dir(store).is_dir() or (kss_dir(store) / "catalog.json").exists():
                rebuild_catalog(store)
        except Exception as e:  # noqa: BLE001
            log("prices_loop:", e)


def save_price(store, name, data):
    """Кладёт прайс Excel в папку прайсов; прежний прайс того же поставщика убирает в «Архив»."""
    try:
        if data[:4] == b"\xd0\xcf\x11\xe0":
            data = xls_convert(data)
        if data[:2] == b"PK":
            name = re.sub(r"\.xlsx?$", "", name, flags=re.I) + ".xlsx"     # под именем .xls бывает новая книга
        sys.path.insert(0, str(HERE)); import katalog_build  # noqa: PLC0415
        found = katalog_build.count(data, name)
    except ImportError as e:
        raise ValueError(f"не установлены библиотеки для прайсов ({e})") from e
    except Exception as e:  # noqa: BLE001 — повреждённый или чужой файл
        raise ValueError(f"Прайс не читается: {str(e)[:120]}") from e
    if not found:
        raise ValueError("В файле не найдено ни одной позиции с названием — прайс не принят, каталог не изменён.")
    d = price_dir(store)
    d.mkdir(parents=True, exist_ok=True)
    try:
        sys.path.insert(0, str(HERE)); import katalog_build  # noqa: PLC0415
        src = katalog_build.source_name(name)
        arch = d / "Архив"
        for old in d.glob("*.xls*"):
            if old.name != name and katalog_build.source_name(old.name) == src:
                arch.mkdir(exist_ok=True); old.replace(arch / f"{datetime.now():%Y-%m-%d}_{old.name}")
    except Exception as e:  # noqa: BLE001
        log("Архив прайсов:", e)
    (d / name).write_bytes(data)
    return d


def tg_price_file(store, msg):
    """Прайс Excel, пересланный боту: сохранить и пересобрать каталог. Возвращает ответ пользователю."""
    doc = msg.get("document") or {}
    name = re.sub(r'[\\/:*?"<>|]+', " ", str(doc.get("file_name") or "")).strip().lstrip("~.$ ")
    if not name.lower().endswith((".xlsx", ".xls")):
        return "Прайс принимается файлом Excel (.xlsx или .xls). PDF откройте на компьютере и сохраните как .xlsx."
    if int(doc.get("file_size") or 0) > 20_000_000:
        return "Telegram не даёт ботам скачивать файлы больше 20 МБ. Загрузите этот прайс в программе: Каталог → «Загрузить новый прайс-лист»."
    chat = (msg.get("forward_origin") or {}).get("chat") or msg.get("forward_from_chat") or {}
    channel = str(chat.get("username") or "")
    if channel and channel.lower() not in name.lower():
        name = f"{channel} {name}"          # по каналу программа узнаёт поставщика
    try:
        path = tg_req(store, "getFile", {"file_id": doc.get("file_id")})["file_path"]
        base = (os.environ.get("TG_API_BASE") or "https://api.telegram.org").rstrip("/")
        with urllib.request.urlopen(f"{base}/file/bot{tg_token(store)}/{path}", timeout=120) as r:
            data = r.read(20_000_001)
        if not data.startswith((b"PK", b"\xd0\xcf\x11\xe0")):
            return "Это не файл Excel."
        save_price(store, name, data)
    except ValueError as e:
        return str(e)
    except Exception as e:  # noqa: BLE001 — в тексте ошибки может быть адрес с токеном бота
        log("Прайс из Telegram:", type(e).__name__)
        return "Не удалось скачать файл из Telegram, пришлите ещё раз."
    log("Прайс из Telegram:", name)
    err = rebuild_catalog(store, force=True)
    return f"Файл сохранён, но каталог не пересобран: {err}" if err else f"Прайс «{name}» принят, цены в каталоге обновлены."


# ======================= Цены из Telegram-каналов =======================
PRICE_LOCK = threading.Lock()


def tg_prices_save(store, data):
    store.set_meta("tgprices", data)
    store.kat_ver = int(time.time())
    store.notify()


def update_tg_prices(store):
    """Читает открытые каналы поставщиков. Возвращает текст ошибки, только если не открылся ни один."""
    if not PRICE_LOCK.acquire(blocking=False):
        return "Обновление уже идёт"
    try:
        chs = tg_prices.channel_names(store.settings().get("priceChannels"))
        data = tg_prices.update(store.meta("tgprices", {}), chs)
        tg_prices_save(store, data)
        bad = [f"{c}: {v.get('error')}" for c, v in data["channels"].items() if not v.get("ok")]
        log("Цены из Telegram:", len(data["items"]), "позиций;", "; ".join(bad) or "все каналы открылись")
        return "; ".join(bad) if len(bad) == len(chs) else None
    finally:
        PRICE_LOCK.release()


def tg_prices_loop(store):
    time.sleep(30)
    while True:
        try:
            if store.settings().get("priceTgAuto") is not False:
                update_tg_prices(store)
        except Exception as e:  # noqa: BLE001
            log("tg_prices_loop:", e)
        time.sleep(6 * 3600)


# ======================= Каталог сайта kss.uz =======================
KSS_LOCK = threading.Lock()
KSS_EVERY = 3.5 * 86400          # два раза в неделю
KSS_RETRY = 6 * 3600


def kss_dir(store):
    return Path(store.path).resolve().parent / "kss"


def update_kss(store):
    """Скачивает каталог и пересобирает katalog.js. Возвращает текст ошибки или None."""
    if not KSS_LOCK.acquire(blocking=False):
        return "Обновление уже идёт"
    try:
        info = {**(store.meta("kss", {}) or {}), "try": time.time()}
        store.set_meta("kss", info)
        try:
            res = kss_prices.sync(kss_dir(store), log=log)
            err = rebuild_catalog(store, force=True)
        except Exception as e:  # noqa: BLE001 — сайт недоступен или отдал не то
            err, res = str(e)[:200], None
        if err:
            info["error"] = err
        else:
            info.update(res, ok=time.time(), error="", at=datetime.now().isoformat(timespec="seconds"))
        store.set_meta("kss", info)
        log("KSS.uz:", err or f"{res['count']} товаров, с ценой {res['priced']}")
        return err
    finally:
        KSS_LOCK.release()


def kss_due(info, now):
    return now - info.get("ok", 0) >= KSS_EVERY and now - info.get("try", 0) >= KSS_RETRY


def kss_loop(store):
    time.sleep(90)
    while True:
        try:
            if store.settings().get("priceKssAuto") is not False and kss_due(store.meta("kss", {}) or {}, time.time()):
                update_kss(store)
        except Exception as e:  # noqa: BLE001
            log("kss_loop:", e)
        time.sleep(1800)


def tg_prices_status(store):
    d = store.meta("tgprices", {}) or {}
    src = {}
    for r in d.get("items", []):
        src[r["src"]] = src.get(r["src"], 0) + 1
    return {"at": d.get("at"), "channels": d.get("channels", {}), "sources": src,
            "list": tg_prices.channel_names(store.settings().get("priceChannels")),
            "kss": {**(store.meta("kss", {}) or {}), "busy": KSS_LOCK.locked()}}


# ======================= Чат-помощник (Claude) =======================
AI_MODEL = "claude-opus-5-5"
AI_CALLS = {}


def ai_status(store):
    cfg = store.meta("ai", {}) or {}
    try:
        import anthropic  # noqa: F401,PLC0415
        sdk = True
    except ImportError:
        sdk = False
    return {"sdk": sdk, "hasKey": bool(cfg.get("key") or os.environ.get("ANTHROPIC_API_KEY")),
            "enabled": cfg.get("enabled", True) is not False, "model": cfg.get("model") or AI_MODEL}


AI_PART_MAX = 20_000_000                   # одна часть для помощника (тот же предел, что в программе)
SPLIT_MAX = 160_000_000                    # все части вместе: страницы с общими картинками копируются в каждую часть


def pdf_split(path, args):
    """Большой PDF — частями: помощник читает каждую часть внимательно и ничего не пропускает.
    Часть — не больше 8 страниц и не больше AI_PART_MAX байт (столько помощник принимает за раз)."""
    from pypdf import PdfWriter
    rd = _pypdf(path)
    total, whole_fits = len(rd.pages), os.path.getsize(path) <= AI_PART_MAX
    if total <= 12 and whole_fits:
        return 200, {"total": total, "parts": [], "unread": []}           # читается целиком
    queue, parts, toobig, size = [(a, min(a + 8, total)) for a in range(0, total, 8)], [], [], 0
    while queue:
        a, b = queue.pop(0)
        w = PdfWriter()
        for n in range(a, b):
            w.add_page(rd.pages[n])
        buf = io.BytesIO()
        w.write(buf)
        if buf.tell() > AI_PART_MAX:
            if b - a == 1:
                toobig.append(b)                                          # одна страница сама не помещается
            else:
                queue[:0] = [(a, (a + b) // 2), ((a + b) // 2, b)]
            continue
        size += buf.tell()
        if size > SPLIT_MAX:
            if whole_fits:
                return 200, {"total": total, "parts": [], "unread": []}   # части тяжелее самого файла — читается целиком
            toobig += range(a + 1, total + 1)
            break
        parts.append({"from": a + 1, "to": b, "data": base64.b64encode(buf.getvalue()).decode()})
    return 200, {"total": total, "parts": parts, "unread": toobig[:200]}


PDF_MAX = 100_000_000                       # наибольший PDF, байт
PDF_ANSWER_MAX = 80_000_000                 # байт ответа на весь файл: дальше страницы называются непрочитанными
PDF_SOFT = 45                               # секунд: столько берёт один заход, остальное — следующим


def _pypdf(path):
    from pypdf import PdfReader
    rd = PdfReader(path)
    if rd.is_encrypted:
        rd.decrypt("")
    return rd


def pdf_text_part(path, args):
    """Текст страниц с сохранением колонок (pypdf, без интернета). Сканы без текстового слоя дадут пустые страницы."""
    rd, out, start = _pypdf(path), [], time.monotonic()
    for n in args["pages"]:
        if out and time.monotonic() - start > PDF_SOFT:
            break
        pg = rd.pages[n - 1]
        try:
            t = pg.extract_text(extraction_mode="layout") or ""
        except MemoryError:
            raise
        except Exception:                                   # noqa: BLE001 — необычный шрифт: читаем без колонок
            t = pg.extract_text() or ""
        out.append([n, t[:400_000]])
    return 200, {"pages": out}


# ---------- Официальные сборники ШНК (PDF с текстовым слоем) → нормы: ресурсы на единицу ----------
_SH_TAB = re.compile(r"Таблица\s+(\d{2})\s*[-–]\s*(\d{2})\s*[-–]\s*(\d{3})")
_SH_FULL = re.compile(r"\b(\d{2})-(\d{2})-(\d{3})-(\d{1,2})\b")
_SH_VAL = re.compile(r"^(?:\d+(?:[.,]\d+)?|[—–-]|\*)$")
_SH_UNIT = re.compile(r"^(чел\.?-ч\.?|маш\.?-ч\.?|м|м2|м3|м\.?п\.?|п\.?м\.?|шт\.?|т|кг|г|л|компл\.?|км|га|кВт\.?-ч|квт-ч)$", re.I)
_SH_ROW = re.compile(r"^\s*([СCПP]\s?\d{2,6}|\d{1,2}(?:\.\d)?)\s+(\S.*)$")


def _sh_code(a, b, c, d):
    return f"{a}-{b}-{c}-{int(d):02d}"


def shnk_parse(pages, prefix=""):
    """Разбор таблиц «Код ресурса | Наименование | Ед. | 04-01-001-1 …» официального сборника ШНК.
    Возвращает нормы {шифр: [наименование, измеритель, [[ресурс, расход]], таблица]} и ресурсы."""
    norms, res, tabs, warn = {}, {}, {}, 0
    global WARNL; WARNL = []
    tab = None
    cols, sec, last, intro, params, state = [], "", None, [], {}, ""
    pend = None  # первая строка шапки «04-01- 04-01-»
    def put(rc, name, unit, kind):
        if rc not in res:
            res[rc] = [re.sub(r"\s+", " ", name).strip(), unit, kind]
    for page in pages:
        for line in page.split("\n"):
            t = line.rstrip()
            if not t.strip():
                continue
            if re.search(r"[.…]{5,}", t):          # оглавление
                continue
            m = _SH_TAB.search(t)
            if m and "Код" not in t:
                if f"{m.group(1)}-{m.group(2)}-{m.group(3)}" in tabs:
                    tab = tabs[f"{m.group(1)}-{m.group(2)}-{m.group(3)}"]; continue
                tab = {"code": f"{m.group(1)}-{m.group(2)}-{m.group(3)}", "title": [], "unit": "", "intro": [], "params": {}}
                tabs[tab["code"]] = tab
                cols, sec, last, state = [], "", None, "title"
                continue
            if not tab:
                continue
            if state == "title":
                if re.search(r"Состав\s+работ|Измеритель", t):
                    state = "body"
                else:
                    tab["title"].append(t.strip())
                    continue
            mu = re.search(r"Измеритель\s*:\s*(.+)", t)
            if mu:
                tab["unit"] = re.sub(r"\s+", " ", mu.group(1)).strip().rstrip(".")
                state = "intro"
                continue
            # шапка с шифрами норм
            heads = re.findall(r"(\d{2})-(\d{2})-\s*$|(\d{2}-\d{2}-)", t)
            if ("Код" in t or "ресурса" in t or pend is not None) and re.search(r"\d{2}-\d{2}-", t) or (pend is not None and re.search(r"\d{3}-\d{1,2}", t)):
                full = _SH_FULL.findall(t)
                if full:
                    cols = [_sh_code(*f) for f in full]; pend = None; sec = ""; last = None; state = "rows"; continue
                if pend is None and re.search(r"\d{2}-\d{2}-(?!\d)", t):
                    pend = re.findall(r"(\d{2})-(\d{2})-(?!\d)", t); continue
                if pend is not None:
                    tails = re.findall(r"(\d{3})-(\d{1,2})\b", t)
                    if tails and len(tails) == len(pend):
                        cols = [_sh_code(a, b, c, d) for (a, b), (c, d) in zip(pend, tails)]
                        state = "rows"; sec = ""; last = None
                    pend = None
                    continue
            if state == "intro" or (state != "rows" and _SH_FULL.search(t)):
                ps = re.findall(r"(\d{2}-\d{2}-\d{3}-\d{1,2})\s+(.+?)(?=\s{2,}\d{2}-\d{2}-\d{3}-\d|\s*$)", t.strip())
                if ps:
                    for c, txt in ps:
                        a, b, cc, d = c.split("-")
                        tab["params"][_sh_code(a, b, cc, d)] = re.sub(r"\s+", " ", txt).strip()
                    state = "params"
                elif state == "intro":
                    tab["intro"].append(t.strip())
                continue
            if state != "rows" or not cols:
                continue
            mr = _SH_ROW.match(t)
            toks = t.split()
            n = len(cols)
            vals = toks[-n:] if len(toks) >= n else []
            hasv = len(vals) == n and all(_SH_VAL.match(v) for v in vals)
            if mr:
                code, rest = mr.group(1), mr.group(2)
                if not hasv:
                    up = rest.upper()
                    if "МАШИН" in up: sec = "M"; last = None; continue
                    if "МАТЕРИАЛ" in up: sec = "T"; last = None; continue
                    if "ОБОРУДОВАН" in up: sec = "E"; last = None; continue
                    if re.match(r"^[СCПP]", code):  # ресурс, а значения ушли в следующую строку
                        warn += 1; WARNL.append(t.strip()[:120])
                    continue
                if all(v in ("*", "—", "–", "-") for v in vals):
                    if "МАТЕРИАЛ" in rest.upper(): sec = "T"
                    last = None; continue
                body = rest.split()[:-n]
                unit = ""
                if body and _SH_UNIT.match(body[-1]):
                    unit = body.pop()
                name = " ".join(body)
                cu = code.replace(" ", "").replace("C", "С").replace("P", "П")
                low = name.lower()
                if cu == "1" and "рабоч" in low: rc, kind = "L", "L"
                elif cu == "2" and "машинист" in low: rc, kind = "LM", "LM"
                elif cu[0] in "СП": rc, kind = cu, ("M" if "маш" in unit.lower() else (sec or "T"))
                else:
                    last = None; continue
                fresh = rc not in res
                put(rc, name, unit, kind)
                for c, v in zip(cols, vals):
                    if _SH_VAL.match(v) and v[0].isdigit():
                        q = float(v.replace(",", "."))
                        if q > 0:
                            norms.setdefault(c, []).append([rc, q])
                last = rc if fresh else None
            elif last and last not in ("L", "LM") and not hasv and not re.match(r"^\s*\d+\s*$", t):
                res[last][0] = (res[last][0] + " " + re.sub(r"\s+", " ", t).strip())[:300]
    out = {}
    for c, rr in norms.items():
        tc = c[:9]; tb = tabs.get(tc) or {}
        title = re.sub(r"\s+", " ", " ".join(tb.get("title", []))).strip()
        intro = re.sub(r"\s+", " ", " ".join(tb.get("intro", []))).strip()
        par = tb.get("params", {}).get(c, "")
        name = (intro + " " + par).strip() if intro and par else (title + (" — " + par if par else ""))
        seen = {}
        for rc, q in rr:
            seen[rc] = q
        out[prefix + c] = [name or title or ("Таблица " + tc), tb.get("unit", ""), [[k, v] for k, v in seen.items()], "Таблица " + tc]
    return {"norms": out, "res": res, "tables": len(tabs), "warn": warn}


def pdf_norms(path, args):
    """path — файл с текстом страниц (JSON), извлечённым заранее по частям."""
    pages = json.loads(Path(path).read_text("utf-8"))
    d = shnk_parse(pages, str(args.get("prefix") or "")[:4])
    head = " ".join(p[:3000] for p in pages[:3])
    d["title"] = re.sub(r"\s+", " ", (re.search(r"(ШН[КҚ]\s*\d\.\d{2}\.\d{2}\s*-\s*\d{2})", head) or [""])[0] if re.search(r"ШН[КҚ]", head) else "").strip()
    d["kind"] = "4.17" if re.search(r"МОНТАЖ\s+ОБОРУДОВАНИЯ|4\.17", head) else "4.02" if re.search(r"СТРОИТЕЛЬНЫЕ\s+РАБОТЫ|4\.02", head) else ("pnr" if re.search(r"ПУСКОНАЛАДОЧ", head) else "")
    return 200, d


AI_TOOL_NAMES = {"rows", "spec", "search_catalog", "find_customers", "debtors", "customer_statement", "supplier_balances", "stock",
                 "find_documents", "sales_report", "list_quotes", "list_services", "create_job", "create_quote", "add_customer",
                 "add_records", "open_section", "layout"}
AI_DAILY = 400
AI_DAY = {}


PLAN_MAX, PLAN_QUOTA, PLAN_PER_EST = 8_000_000, 2_000_000_000, 300_000_000


def plan_upload(store, body):
    try:
        data = base64.b64decode(str(body.get("data") or ""), validate=True)
    except ValueError:
        return 400, {"error": "Картинка передана неверно"}
    if not data.startswith(b"\xff\xd8") or len(data) > PLAN_MAX:
        return 400, {"error": "Нужна картинка JPEG не больше 8 МБ"}
    pid = store.plan_add(str(body.get("est") or "")[:64], data)
    if pid == "":
        return 400, {"error": "Смета ещё не сохранена на сервере — подождите несколько секунд и повторите"}
    return (200, {"id": pid}) if pid else (400, {"error": "Место для чертежей на сервере закончилось"})


def pdf_pages_part(path, args):
    """Страницы картинками: thumbs — миниатюры с подписями, иначе листы в цвете проекта."""
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(path)
    thumbs, out, start = args.get("thumbs"), [], time.monotonic()
    for n in args["pages"]:
        if out and time.monotonic() - start > PDF_SOFT:
            break
        page = doc[n - 1]
        w, h = page.get_size()                              # с учётом поворота страницы
        side = 260 if thumbs else 4600
        img = page.render(scale=side / max(w, h, 1), grayscale=bool(thumbs)).to_pil()
        buf = io.BytesIO()
        img.convert("L" if thumbs else "RGB").save(buf, "JPEG", quality=55 if thumbs else 60)
        out.append({"page": n, "w": img.width, "h": img.height,
                    "text": page.get_textpage().get_text_bounded()[:600] if thumbs else "",
                    "src": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()})
    return 200, {"pages": out}


def pdf_exact_part(path, args):
    """Точное чтение проекта без ИИ (pdf_exact.py)."""
    import pdf_exact
    return 200, pdf_exact.read(Path(path).read_bytes(), set(args["pages"]))


def pdf_info(path, args):
    """Открывается ли файл и сколько в нём страниц."""
    if args.get("lib") == "pypdf":
        return 200, {"total": len(_pypdf(path).pages)}
    import pypdfium2 as pdfium
    return 200, {"total": len(pdfium.PdfDocument(path))}


def pdf_limit_probe(path, args):
    """Самопроверка: действует ли предел памяти на этом компьютере."""
    if not limit_memory(PDF_MEMORY):
        return 200, {"limit": False}
    try:
        bytearray(PDF_MEMORY)
    except MemoryError:
        return 200, {"limit": True}
    return 200, {"limit": False}


# ---------- Разбор PDF — только отдельным процессом ----------
# Испорченный или огромный файл не должен подвесить или уронить сервер, за которым работают все сотрудники:
# у каждого захода свой процесс с пределом времени и памяти. Большой файл читается по частям; страница,
# которая не читается, пропускается и называется по номеру — остальные не теряются.
def price_part(path, args):
    import oldoffice  # noqa: PLC0415
    data, cut = oldoffice.xls_to_xlsx(Path(path).read_bytes())
    return 200, {"data": base64.b64encode(data).decode(), "cut": cut}


def old_part(path, args):
    import oldoffice  # noqa: PLC0415 — xlrd нужен только здесь
    return 200, oldoffice.read(Path(path).read_bytes())


PDF_KINDS = {"info": pdf_info, "text": pdf_text_part, "norms": pdf_norms, "pages": pdf_pages_part,
             "split": pdf_split, "exact": pdf_exact_part, "limit": pdf_limit_probe, "old": old_part, "price": price_part}
PDF_PART_SECONDS = 180          # один заход
PDF_TOTAL_SECONDS = 1500        # весь файл
PDF_CHUNK = 20                  # страниц за заход
PDF_PAGE_MAX = 1000             # страниц в одном файле
OLD_MAX = 30_000_000            # .xls и .doc
OLD_ANSWER_MAX = 60_000_000
OLD_BUSY = set()                # один .xls/.doc от пользователя за раз
PDF_BAD_MAX = 20                # столько нечитаемых страниц — дальше файл не мучаем
PDF_SLOTS = threading.BoundedSemaphore(2)
PDF_QUEUE = threading.BoundedSemaphore(6)                  # два читаются и не больше четырёх ждут
PDF_BROKEN = "PDF не открывается: файл повреждён, защищён паролем или устроен так, что прочитать его нельзя"


PDF_ROUTES = ("/api/pdftext", "/api/pdfnorms", "/api/pdfpages", "/api/pdfexact", "/api/pdfsplit", "/api/pdfold")   # old — .xls и .doc


def pdf_temp():
    """Папка для читаемых сейчас PDF: что осталось после выключения компьютера, стирается при запуске сервера."""
    folder = Path(tempfile.gettempdir()) / "uchet_pdf"
    folder.mkdir(mode=0o700, exist_ok=True)
    return str(folder)


def pdf_temp_clear():
    for f in Path(pdf_temp()).iterdir():
        try:
            if time.time() - f.stat().st_mtime > 3600:
                f.unlink()
        except OSError:
            pass


def ram_bytes():
    try:
        if os.name != "nt":
            return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
        import ctypes

        class Status(ctypes.Structure):
            _fields_ = [("size", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [(f"v{i}", ctypes.c_uint64) for i in range(7)]
        st = Status()
        st.size = ctypes.sizeof(st)
        ctypes.WinDLL("kernel32").GlobalMemoryStatusEx(ctypes.byref(st))
        return st.v0
    except (OSError, ValueError, AttributeError):
        return 0


PDF_MEMORY = max(1_500_000_000, min(ram_bytes() // 3, 4_000_000_000))


def limit_memory(limit):
    """Предел памяти для этого процесса: выше него разбор падает один, не забирая память компьютера."""
    if os.name != "nt":
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
        return True
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("flags", wintypes.DWORD), ("c", ctypes.c_size_t),
                    ("d", ctypes.c_size_t), ("e", wintypes.DWORD), ("f", ctypes.c_size_t), ("g", wintypes.DWORD), ("h", wintypes.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("basic", Basic), ("io", ctypes.c_uint64 * 6), ("process", ctypes.c_size_t), ("job", ctypes.c_size_t),
                    ("peak_process", ctypes.c_size_t), ("peak_job", ctypes.c_size_t)]
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype, k.CreateJobObjectW.argtypes = wintypes.HANDLE, [ctypes.c_void_p, wintypes.LPCWSTR]
    k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    k.GetCurrentProcess.restype = wintypes.HANDLE
    info = Extended()
    info.basic.flags, info.process = 0x100, limit          # JOB_OBJECT_LIMIT_PROCESS_MEMORY
    job = k.CreateJobObjectW(None, None)
    return bool(job and k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
                and k.AssignProcessToJobObject(job, k.GetCurrentProcess()))


def _pdf_process(kind, path, args, seconds):
    """Один заход: дочерний процесс → (код, ответ). Упал или не успел — (400, причина)."""
    try:
        r = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--pdf-job", kind, path],
                           input=json.dumps(args).encode(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           timeout=seconds, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        return 400, {"error": "PDF читается слишком долго"}
    except OSError as e:
        return 500, {"error": f"Не удалось запустить чтение PDF: {e}"}
    try:
        if r.returncode:
            raise ValueError
        if kind == "old" and len(r.stdout) > OLD_ANSWER_MAX:
            return 400, {"error": "В файле слишком много текста"}
        code, res = json.loads(r.stdout)
        if code == 200 and isinstance(res, dict):
            res["_size"] = len(r.stdout)
        return int(code), res
    except (ValueError, TypeError):
        return 400, {"error": PDF_BROKEN}


def _pdf_ranges(kind, path, wanted, args):
    """Читает страницы заход за заходом. Сломавшийся заход делится пополам, пока не найдётся виновная страница."""
    got, unread, i, size, end = [], [], 0, PDF_CHUNK, time.monotonic() + PDF_TOTAL_SECONDS
    total_size = 0
    while i < len(wanted):
        left = end - time.monotonic()
        if left <= 0 or len(unread) >= PDF_BAD_MAX or total_size > PDF_ANSWER_MAX:
            unread += wanted[i:]
            break
        chunk = wanted[i:i + size]
        code, res = _pdf_process(kind, path, {**args, "pages": chunk}, min(PDF_PART_SECONDS, left))
        if code in (500, 501):
            return code, res, unread
        if code == 200 and res.get("pages"):
            got.append(res)
            i += len(res["pages"])
            total_size += res.pop("_size", 0)
            size = PDF_CHUNK
        elif len(chunk) > 1:
            size = len(chunk) // 2
        else:
            unread.append(chunk[0])
            i += 1
            size = PDF_CHUNK
    return 200, got, unread


def _pdf_work(kind, path, body):
    lib = "pypdf" if kind in ("text", "norms", "split") else "pdfium"
    code, info = _pdf_process("info", path, {"lib": lib}, PDF_PART_SECONDS)
    if code != 200:
        return code, info
    total = info["total"]
    if not isinstance(total, int) or not 0 <= total <= 1_000_000:          # число страниц берётся из самого файла
        return 400, {"error": PDF_BROKEN}
    if kind == "split" and total > 3000:
        return 200, {"total": total, "parts": []}
    if kind == "split":
        code, res = _pdf_process("split", path, {}, PDF_PART_SECONDS * 3)
        res.pop("_size", None)
        return code, res
    try:
        asked = [int(n) for n in (body.get("pages") or [])[:PDF_PAGE_MAX]]
    except (ValueError, TypeError, OverflowError):
        return 400, {"error": "Файл передан неверно"}
    wanted = sorted({n for n in asked if 1 <= n <= total})
    thumbs = kind == "pages" and not asked
    if kind == "pages":
        wanted = list(range(1, min(total, PDF_PAGE_MAX) + 1)) if thumbs else wanted[:12]
    elif not asked:
        wanted = list(range(1, min(total, PDF_PAGE_MAX) + 1))
    part_kind = "text" if kind == "norms" else kind
    code, got, unread = _pdf_ranges(part_kind, path, wanted, {"thumbs": thumbs})
    if code != 200:
        return code, got
    if wanted and not got:
        return 400, {"error": PDF_BROKEN}
    if not asked and total > PDF_PAGE_MAX:
        unread += range(PDF_PAGE_MAX + 1, min(total, PDF_PAGE_MAX + 100) + 1)
    if kind == "pages":
        return 200, {"total": total, "pages": [p for r in got for p in r["pages"]], "unread": unread}
    if kind == "exact":
        stamps = {}
        for r in got:
            for name, n in (r.get("parts") or {}).items():
                stamps[name] = stamps.get(name, 0) + n
        return 200, {"total": total, "pages": [p for r in got for p in r["pages"]], "partial": bool(unread),
                     "unread": unread, "part": max(stamps, key=stamps.get) if stamps else ""}
    texts = dict(p for r in got for p in r["pages"])
    pages = [texts.get(n, "") for n in wanted]
    if kind == "text":
        return 200, {"pages": pages, "unread": unread}
    fd, joined = tempfile.mkstemp(suffix=".json", dir=pdf_temp())
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(pages, f)
        code, res = _pdf_process("norms", joined, {"prefix": body.get("prefix")}, PDF_PART_SECONDS * 2)
    finally:
        os.unlink(joined)
    if code == 200:
        res.pop("_size", None)
        res["unread"] = unread
    return code, res


def pdf_job(kind, body, queued=False):
    """Разбор PDF из запроса: kind — text, norms, pages, split или exact. Возвращает (код ответа, ответ)."""
    busy = 503, {"error": "Сервер ещё читает предыдущие файлы — повторите через минуту"}
    try:
        data = base64.b64decode(str(body.pop("data", "") or ""), validate=True)
    except (ValueError, TypeError):
        return 400, {"error": "Файл передан неверно"}
    if not 0 < len(data) <= PDF_MAX:
        return 400, {"error": f"PDF пустой или больше {PDF_MAX // 1_000_000} МБ"}
    if kind == "old" and len(data) > OLD_MAX:
        return 400, {"error": f"Файл больше {OLD_MAX // 1_000_000} МБ"}
    if kind != "old" and b"%PDF" not in data[:1024]:
        return 400, {"error": "Это не PDF"}
    if not queued and not PDF_QUEUE.acquire(blocking=False):
        return busy
    path = ""
    try:
        fd, path = tempfile.mkstemp(suffix=".pdf", dir=pdf_temp())
        with os.fdopen(fd, "wb") as f:                     # пока файл ждёт очереди, в памяти сервера его нет
            f.write(data)
        del data
        if not PDF_SLOTS.acquire(timeout=PDF_PART_SECONDS):
            return busy
        try:
            if kind == "old":
                code, res = _pdf_process(kind, path, {}, PDF_PART_SECONDS)
                if isinstance(res, dict):
                    res.pop("_size", None)
                return code, res
            return _pdf_work(kind, path, body)
        finally:
            PDF_SLOTS.release()
    except OSError as e:
        return 500, {"error": f"Не удалось прочитать PDF: {e.strerror or e}"}
    finally:
        if not queued:
            PDF_QUEUE.release()
        if path and os.path.exists(path):
            os.unlink(path)


def pdf_job_child(kind, path):
    """Дочерний процесс: параметры на входе, ответ на выходе."""
    if kind != "limit":
        try:
            limit_memory(PDF_MEMORY)
        except (OSError, ValueError):
            pass                                           # без предела памяти разбор всё равно отделён от сервера
    out, sys.stdout = sys.stdout.buffer, sys.stderr        # посторонний вывод библиотек не должен попасть в ответ
    try:
        code, res = PDF_KINDS[kind](path, json.loads(sys.stdin.buffer.read()))
    except ImportError:
        code, res = 501, {"error": "На сервере нет модуля для чтения файлов — переустановите сервер или выполните: pip install pypdf pypdfium2 xlrd"}
    except MemoryError:
        code, res = 400, {"error": PDF_BROKEN}
    except Exception as e:                                  # noqa: BLE001 — повреждённый или защищённый файл
        code, res = 400, {"error": f"{'Файл' if kind == 'old' else 'PDF'} не открывается: {str(e)[:120]}"}
    out.write(json.dumps([code, res], ensure_ascii=False, allow_nan=False).encode("utf-8", "replace"))   # без одиночных суррогатов


def sample_pdf(pages, extra=(), stream_dict=""):
    """Маленький PDF из готовых команд рисования — для самопроверки и тестов."""
    n = len(pages)
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(n))
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", f"<< /Type /Pages /Count {n} /Kids [{kids}] >>".encode()]
    font = 3 + 2 * n
    for i, content in enumerate(pages):
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents {4 + 2 * i} 0 R /Resources << /Font << /F1 {font} 0 R >> >> >>".encode())
        data = content.encode("latin-1") if isinstance(content, str) else content
        objs.append(f"<< /Length {len(data)} {stream_dict}>>\nstream\n".encode() + data + b"\nendstream")
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    objs += [o.encode("latin-1") if isinstance(o, str) else o for o in extra]
    out, offs = bytearray(b"%PDF-1.5\n"), []
    for i, o in enumerate(objs):
        offs.append(len(out))
        out += f"{i + 1} 0 obj\n".encode() + o + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offs).encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def app_version():
    try:
        m = re.search(r"APP_VER='([0-9.]+)'", Path(__file__).with_name("Vzaimoraschety.html").read_text("utf-8", "replace"))
    except OSError:
        m = None
    return m.group(1) if m else ""


def self_check(store):
    """Проверка этого компьютера изнутри установленной программы. Ничего в базе не меняет; имён и адресов не сообщает."""
    checks = []

    def add(name, ok, detail=""):
        checks.append({"name": name, "ok": bool(ok), "detail": str(detail)[:200]})

    add("Windows и Python", True, f"{platform.system()} {platform.release()} ({platform.version()}), Python {platform.python_version()}, {platform.machine()}")
    ram = ram_bytes()
    add("Память компьютера", ram >= 3_500_000_000, f"{ram / 1e9:.1f} ГБ" if ram else "не определена")
    free = shutil.disk_usage(Path(store.path).resolve().parent).free
    add("Свободное место на диске с базой", free > 2_000_000_000, f"{free / 1e9:.1f} ГБ")
    reader = sqlite3.connect(Path(store.path).resolve().as_uri() + "?mode=ro", uri=True, timeout=30)
    try:                                                    # своё соединение: сотрудники не ждут конца проверки
        state = reader.execute("PRAGMA quick_check").fetchone()[0]
    finally:
        reader.close()
    add("База данных цела", state == "ok", state)
    text = "BT /F1 12 Tf " + "".join(f"1 0 0 1 60 {700 - 20 * i} Tm (Line {i} test 100) Tj " for i in range(6)) + "ET"
    sample = base64.b64encode(sample_pdf([text] * 14)).decode()
    for kind, title in (("text", "Импорт текста из PDF"), ("exact", "Точное чтение проекта"), ("pages", "Листы PDF картинками"), ("split", "Разбиение большого PDF")):
        start = time.monotonic()
        code, res = pdf_job(kind, {"data": sample, **({"pages": [1]} if kind == "pages" else {})})
        ok = code == 200 and not res.get("unread") and (res.get("parts") if kind == "split" else res.get("pages"))
        add(title, ok, f"{time.monotonic() - start:.1f} с" if ok else res.get("error", code))
    code, res = pdf_job("pages", {"data": base64.b64encode(b"%PDF-1.7 broken").decode()})
    add("Испорченный файл получает отказ, программа работает", code == 400, res.get("error", code))
    fd, empty = tempfile.mkstemp()
    os.close(fd)
    try:
        code, res = _pdf_process("limit", empty, {}, 60)
    finally:
        os.unlink(empty)
    add("Ограничение памяти при чтении PDF", code == 200 and res.get("limit"), f"не больше {PDF_MEMORY / 1e9:.1f} ГБ на файл")
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        def run(*cmd):
            try:
                return subprocess.run(cmd, capture_output=True, timeout=30, creationflags=flags).returncode == 0
            except (OSError, subprocess.TimeoutExpired):
                return False
        add("Автозапуск при включении компьютера", run("schtasks", "/Query", "/TN", "MobilineUchet"))
        add("Правило брандмауэра для рабочих мест", run("netsh", "advfirewall", "firewall", "show", "rule", "name=Mobiline Uchet discovery"))
    return {"version": app_version(), "ok": all(c["ok"] for c in checks), "checks": checks}


def ai_request_error(body):
    """Помощник — только для задач программы: свои инструменты, без серверных инструментов и огромных инструкций."""
    tools = body.get("tools") or []
    if not isinstance(tools, list) or any(not isinstance(t, dict) or t.get("type", "custom") != "custom" or t.get("name") not in AI_TOOL_NAMES for t in tools):
        return "Неизвестный инструмент помощника"
    if len(str(body.get("system") or "")) > 100_000 or len(json.dumps(tools)) > 100_000:
        return "Слишком большой запрос к помощнику"
    return None


def deep_request(body):
    """Долгое чтение проекта (большой ответ, повышенное усердие) включается именем инструмента."""
    tools = body.get("tools")
    return isinstance(tools, list) and any(isinstance(t, dict) and t.get("name") in ("spec", "layout") for t in tools)


def ai_call(store, user, body, ping=None):
    """Один шаг диалога: браузер присылает историю и описание инструментов, сервер добавляет ключ и вызывает Claude.
    Инструменты (поиск по базе, создание документов) выполняет программа в браузере с правами пользователя."""
    err = ai_request_error(body)
    if err:
        return 400, {"error": err}
    st = ai_status(store)
    if not st["sdk"]:
        return 503, {"error": "На сервере не установлена библиотека anthropic. Выполните: pip install anthropic"}
    if not st["hasKey"]:
        return 503, {"error": "Не задан ключ Claude API. Администратор вводит его в Настройках → ИИ-агент."}
    if not st["enabled"]:
        return 503, {"error": "Помощник отключён администратором."}
    now = time.time()
    calls = [t for t in AI_CALLS.get(user["id"], []) if now - t < 60]
    if len(calls) >= 30:
        return 429, {"error": "Слишком много запросов к помощнику. Подождите минуту."}
    AI_CALLS[user["id"]] = calls + [now]
    day = (user["id"], datetime.now().date())
    limit = int(num((store.meta("ai", {}) or {}).get("dailyLimit"))) or AI_DAILY
    if AI_DAY.get(day, 0) >= limit:
        return 429, {"error": f"Исчерпан дневной лимит помощника ({limit} запросов)"}
    AI_DAY[day] = AI_DAY.get(day, 0) + 1
    messages, tools, system = body.get("messages"), body.get("tools") or [], str(body.get("system") or "")
    if not isinstance(messages, list) or not messages:
        return 400, {"error": "Пустой запрос"}
    tc = body.get("tool_choice")
    extra = {"tool_choice": tc} if isinstance(tc, dict) and tc.get("type") in ("auto", "any", "tool") else {}
    return ai_raw(store, st, system, tools, messages, extra, ping)


def ai_raw(store, st, system, tools, messages, extra=None, ping=None):
    import anthropic  # noqa: PLC0415
    cfg = store.meta("ai", {}) or {}
    client = anthropic.Anthropic(api_key=cfg.get("key")) if cfg.get("key") else anthropic.Anthropic()
    try:
        # чтение проекта: внимательнее и с большим запасом ответа, иначе в крупном проекте позиции теряются
        deep = [t.get("name") for t in tools] in (["spec"], ["layout"])
        params = dict(
            model=st["model"],
            max_tokens=64000 if deep else 16000,
            system=system,
            tools=tools,
            messages=messages,
            output_config={"effort": "high" if deep else "medium"},
            cache_control={"type": "ephemeral"},          # кэш неизменной части (инструкции и инструменты)
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",                          # при отказе модели запрос продолжит запасная модель
            **(extra or {}),
        )
        if deep:                                                  # долгий ответ получаем потоком
            with client.beta.messages.stream(**params) as stream:
                for _ in stream:
                    if ping:
                        ping()
                resp = stream.get_final_message()
        else:
            resp = client.beta.messages.create(**params)
    except anthropic.AuthenticationError:
        return 502, {"error": "Ключ Claude API неверный или отозван. Проверьте его в настройках."}
    except anthropic.PermissionDeniedError:
        return 502, {"error": "У ключа API нет доступа к модели помощника."}
    except anthropic.RateLimitError:
        return 429, {"error": "Превышен лимит запросов к Claude. Попробуйте через минуту."}
    except anthropic.BadRequestError as e:
        return 400, {"error": f"Claude отклонил запрос: {e.message}"}
    except anthropic.APIStatusError as e:
        return 502, {"error": f"Ошибка сервиса Claude ({e.status_code}). Попробуйте позже."}
    except anthropic.APIConnectionError:
        return 502, {"error": "Нет связи с сервисом Claude. Проверьте интернет на сервере."}
    usage = resp.usage
    return 200, {
        "content": [b.model_dump(mode="json", exclude_none=True) for b in resp.content],
        "stop_reason": resp.stop_reason,
        "stop_details": resp.stop_details.model_dump(mode="json") if getattr(resp, "stop_details", None) else None,
        "model": resp.model,
        "usage": {"in": usage.input_tokens, "out": usage.output_tokens,
                  "cache": getattr(usage, "cache_read_input_tokens", 0) or 0},
    }


# ======================= Telegram-бот (@MobilineWestAI_bot) =======================
# Токен бота хранится только в базе сервера (вводит администратор в Настройках). Сотрудник привязывает свой
# Telegram одноразовым кодом из «Моего профиля»; бот отвечает с правами этого сотрудника.
TG_DEFAULT_BOT = "MobilineWestAI_bot"
TG = {"me": None, "tok": None, "error": None, "ok": None}
TG_CODES = {}          # код -> (id пользователя, срок)
TG_HIST = {}           # chat_id -> последние реплики для ИИ
TG_LOCK = threading.Lock()


def tg_cfg(store):
    return store.meta("tg", {}) or {}


def tg_token(store):
    return tg_cfg(store).get("token") or ""


def tg_req(store, method, params=None, timeout=30):
    base = (os.environ.get("TG_API_BASE") or "https://api.telegram.org").rstrip("/")
    req = urllib.request.Request(f"{base}/bot{tg_token(store)}/{method}", data=json.dumps(params or {}).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            res = json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            res = json.loads(e.read())
        except Exception:  # noqa: BLE001
            res = {"ok": False, "description": f"HTTP {e.code}"}
    if not res.get("ok"):
        d = str(res.get("description") or "ошибка Telegram")
        if "Unauthorized" in d or "Not Found" in d:
            d = "Telegram не принял токен бота — проверьте его в Настройках"
        raise RuntimeError(d)
    return res.get("result")


def tg_send(store, chat_id, text):
    text = str(text or "").strip() or "—"
    while text:
        part, text = text[:4000], text[4000:]
        try:
            tg_req(store, "sendMessage", {"chat_id": chat_id, "text": part, "disable_web_page_preview": True}, timeout=20)
        except Exception as e:  # noqa: BLE001
            log("tg send:", e); return


def tg_links(store):
    return store.meta("tg_links", {}) or {}


def tg_user(store, uid):
    with store.lock:
        r = store.db.execute("SELECT id, login, name, role, emp_id, active FROM users WHERE id=?", (uid,)).fetchone()
    return store._user_row(r) if r else None


def tg_status(store, me):
    cfg, links = tg_cfg(store), tg_links(store)
    mine = next((v for v in links.values() if v.get("uid") == me["id"]), None)
    out = {"configured": bool(cfg.get("token")), "enabled": cfg.get("enabled", True) is not False,
           "bot": (TG["me"] or {}).get("username") or cfg.get("bot") or TG_DEFAULT_BOT,
           "linked": bool(mine), "tgName": (mine or {}).get("name", ""), "notify": bool((mine or {}).get("notify"))}
    if "set:server" in store.perms(me["role"]):
        out.update(error=TG["error"], lastOk=TG["ok"], linkedCount=len(links), online=bool(TG["me"]) and not TG["error"])
    return out


def tg_link_code(me):
    with TG_LOCK:
        now = time.time()
        for k in [k for k, v in TG_CODES.items() if v[1] < now or v[0] == me["id"]]:
            TG_CODES.pop(k, None)
        code = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6))
        TG_CODES[code] = (me["id"], now + 600)
        return code


# ---------- расчёты (как в программе: долги, остатки) ----------
DOC_SIDE = {"receipt": "sup", "return": "sup", "payment": "sup", "refund": "sup", "opening": "sup", "service": "cus",
            "sale": "cus", "creturn": "cus", "cpay": "cus", "copening": "cus"}
DOC_NAME = {"receipt": "Поступление", "return": "Возврат поставщику", "payment": "Оплата поставщику", "refund": "Возврат денег от пост.",
            "opening": "Нач. сальдо пост.", "service": "Заказ-наряд", "sale": "Реализация", "creturn": "Возврат от покупателя",
            "cpay": "Оплата от покупателя", "copening": "Нач. долг покупателя", "defect": "Акт о браке", "writeoff": "Списание",
            "transfer": "Перемещение", "stockopen": "Нач. остатки"}
MONEY_DOCS = {"payment", "refund", "opening", "cpay", "copening"}
PRICED_DOCS = {"receipt", "return", "sale", "creturn", "stockopen"}


def r2(x):
    return round((x or 0) + 0.0, 2)


def doc_total(d, vat_def):
    k = num(d.get("rate")) or 1
    if d.get("type") in MONEY_DOCS:
        return r2(num(d.get("amount")) * k)
    if d.get("type") == "service":
        lines = [(w.get("qty"), w.get("price")) for w in d.get("works") or []] + \
                [(m.get("qty"), m.get("price")) for m in d.get("materials") or [] if num(m.get("price")) > 0]
    elif d.get("type") in PRICED_DOCS:
        lines = [(l.get("qty"), l.get("price")) for l in d.get("lines") or []]
    else:
        return 0.0
    rate = num(d.get("vatRate") if d.get("vatRate") is not None else vat_def)
    mode = "none" if d.get("type") == "stockopen" else (d.get("vatMode") or "incl")
    tot = 0.0
    for q, p in lines:
        base = r2(num(q) * num(p))
        tot += r2(base + r2(base * rate / 100)) if mode == "excl" else base
    return r2(tot * k)


def doc_effect(d, vat_def):
    t = d.get("type")
    if t not in DOC_SIDE or (t == "service" and d.get("status") not in ("done", "issued")):
        return 0.0
    v = doc_total(d, vat_def)
    if t in ("receipt", "refund", "sale", "service"):
        return v
    if t in ("return", "payment", "creturn", "cpay"):
        return -v
    return -v if d.get("dir") == "advance" else v


def bot_data(store):
    a = store.all()["data"]
    st = store.settings()
    docs = sorted(a.get("docs") or [], key=lambda d: (str(d.get("date") or ""), d.get("created") or 0))
    return a, docs, num(st.get("vat") if st.get("vat") is not None else 12), st


def bot_debtors(store, query="", min_days=0, limit=15):
    a, docs, vat, _ = bot_data(store)
    today_s = datetime.now().strftime("%Y-%m-%d")
    by = {}
    for d in docs:
        if DOC_SIDE.get(d.get("type")) != "cus" or str(d.get("date") or "") > today_s:
            continue
        e = doc_effect(d, vat)
        if not e:
            continue
        x = by.setdefault(d.get("customerId"), {"ch": [], "cr": 0.0, "last_pay": None})
        if e > 0:
            x["ch"].append([d.get("date"), e])
        else:
            x["cr"] += -e
        if d.get("type") == "cpay":
            x["last_pay"] = d.get("date")
    names = {c["id"]: c for c in a.get("customers") or []}
    q = query.strip().lower()
    out = []
    for cid, x in by.items():
        c = names.get(cid)
        if not c or (q and q not in str(c.get("name", "")).lower() and q not in str(c.get("inn", ""))):
            continue
        cr = x["cr"]; total = 0.0; oldest = None
        for ch in x["ch"]:
            used = min(ch[1], cr); ch[1] -= used; cr -= used
            if ch[1] > 0.005:
                total += ch[1]; oldest = oldest or ch[0]
        if total < 0.01 and not q:
            continue
        days = (datetime.now() - datetime.strptime(oldest, "%Y-%m-%d")).days if oldest else 0
        if min_days and days < min_days:
            continue
        out.append({"customer": c.get("name"), "debt": r2(total), "oldest": oldest, "days": days, "prepaid": r2(cr) or None, "last_payment": x["last_pay"]})
    out.sort(key=lambda r: -r["debt"])
    return out[:limit], r2(sum(r["debt"] for r in out)), len(out)


def bot_stock(store, query="", limit=25):
    a, docs, _, _ = bot_data(store)
    st = {}
    for d in docs:
        t = d.get("type")
        lines = d.get("materials") if t == "service" else d.get("lines")
        if t == "service" and d.get("status") not in ("done", "issued"):
            continue
        for l in lines or []:
            iid = l.get("itemId")
            if not iid:
                continue
            q = num(l.get("qty")); s = st.setdefault(iid, [0.0, 0.0])
            if t in ("receipt", "stockopen", "creturn"): s[0] += q
            elif t == "return": s[1 if d.get("fromDefect") else 0] -= q
            elif t in ("writeoff", "sale", "service"): s[0] -= q
            elif t == "defect": s[0] -= q; s[1] += q
    q = query.strip().lower()
    out = []
    for it in a.get("items") or []:
        g, b = st.get(it["id"], [0.0, 0.0])
        if q and q not in (str(it.get("name", "")) + " " + str(it.get("sku", ""))).lower():
            continue
        if not q and abs(g) < 1e-9 and abs(b) < 1e-9:
            continue
        out.append({"item": it.get("name"), "unit": it.get("unit") or "шт", "good": round(g, 3), "defect": round(b, 3) or None})
    out.sort(key=lambda r: str(r["item"]).lower())
    return out[:limit], len(out)


def bot_docs(store, type_="", query="", limit=10, types=None):
    a, docs, vat, _ = bot_data(store)
    cus = {c["id"]: c.get("name") for c in a.get("customers") or []}
    sup = {c["id"]: c.get("name") for c in a.get("suppliers") or []}
    q = query.strip().lower(); out = []
    for d in reversed(docs):
        if types is not None and d.get("type") not in types:
            continue
        if type_ and d.get("type") != type_:
            continue
        party = cus.get(d.get("customerId")) or sup.get(d.get("supplierId")) or ""
        if q and q not in (party + " " + str(d.get("number")) + " " + str(d.get("comment") or "")).lower():
            continue
        out.append({"date": d.get("date"), "doc": f"{DOC_NAME.get(d.get('type'), d.get('type'))} {d.get('number')}", "party": party,
                    "total": doc_total(d, vat) or None, "status": d.get("status")})
        if len(out) >= limit:
            break
    return out


def bot_summary(store, day=None):
    a, docs, vat, _ = bot_data(store)
    day = day or datetime.now().strftime("%Y-%m-%d")
    paid = sold = 0.0; n = 0
    for d in docs:
        if d.get("date") != day:
            continue
        n += 1
        if d.get("type") == "cpay": paid += doc_total(d, vat)
        if d.get("type") in ("sale", "service") and doc_effect(d, vat) > 0: sold += doc_effect(d, vat)
    top, total, cnt = bot_debtors(store, limit=5)
    over = [r for r in bot_debtors(store, min_days=30, limit=1000)[0]]
    jobs = sum(1 for d in docs if d.get("type") == "service" and d.get("status") in ("accepted", "work"))
    return {"date": day, "documents": n, "customer_payments": r2(paid), "sales_and_jobs": r2(sold), "total_receivable": total,
            "debtors": cnt, "overdue_30_count": len(over), "overdue_30_sum": r2(sum(r["debt"] for r in over)), "open_jobs": jobs, "top_debtors": top}


def money(x):
    return f"{x:,.0f}".replace(",", " ")


def fdate(s):
    return ".".join(reversed(str(s or "").split("-"))) if s else ""


TG_HELP = ("Команды:\n/dolg — должники (или /dolg название — долг одного клиента)\n/ostatki — остатки (или /ostatki запрос)\n"
           "/docs — последние документы\n/svodka — сводка за сегодня\n/notify — утренняя сводка вкл/выкл\n/unlink — отвязать аккаунт\n\n"
           "Можно просто написать вопрос обычными словами — ответит ИИ-агент.")


def tg_groups(store):
    return store.meta("tg_groups", {}) or {}


def tg_group_add(store, chat):
    g = tg_groups(store); cid = str(chat.get("id"))
    old = g.get(cid, {})
    if not old:
        old = {"approved": False}          # получателем станет только после подтверждения администратором
    g[cid] = {**old, "title": str(chat.get("title") or cid)[:120], "type": chat.get("type"), "added": old.get("added") or time.time()}
    store.set_meta("tg_groups", g)


def tg_group_del(store, cid):
    g = tg_groups(store); g.pop(str(cid), None); store.set_meta("tg_groups", g)


def tg_member(store, upd):
    chat = upd.get("chat") or {}
    if chat.get("type") not in ("group", "supergroup", "channel"):
        return
    st = (upd.get("new_chat_member") or {}).get("status")
    if st in ("member", "administrator"):
        tg_group_add(store, chat)
        if chat.get("type") != "channel":
            tg_send(store, chat["id"], "Группа добавлена в программу учёта Mobiline West. Отправка сюда заработает после подтверждения администратором.")
    elif st in ("left", "kicked"):
        tg_group_del(store, chat.get("id"))


TG_KINDS = {"order": ("doc:receipt", "edit:suppliers", "view:ref:suppliers"), "debt": ("see:money",), "text": ("see:money", "doc:receipt")}


def tg_party_allowed(perms, party):
    """Можно ли этой роли закреплять и использовать группу такого контрагента."""
    coll = (party or {}).get("coll")
    if coll == "customers":
        return "see:money" in perms
    if coll == "suppliers":
        return bool(perms & {"edit:suppliers", "doc:receipt", "see:money"})
    return True


def tg_post(store, me, body):
    kind = body.get("kind") if body.get("kind") in TG_KINDS else "text"
    perms = store.perms(me["role"])
    if not any(p in perms for p in TG_KINDS[kind]):
        return 403, {"error": "Нет прав на такую отправку"}
    if not tg_token(store) or tg_cfg(store).get("enabled", True) is False:
        return 503, {"error": "Telegram-бот не подключён (Настройки → Telegram-бот)"}
    chat = str(body.get("chat") or "")
    groups = tg_groups(store)
    if chat not in groups:
        return 400, {"error": "Группа не найдена. Добавьте бота в группу Telegram, и она появится в списке."}
    if not groups[chat].get("approved", True):
        return 403, {"error": "Группа ждёт подтверждения администратора (раздел «Рассылки в Telegram»)"}
    bound = groups[chat].get("party")
    want = body.get("party") if isinstance(body.get("party"), dict) else None
    if not tg_party_allowed(perms, bound) or not tg_party_allowed(perms, want):
        return 403, {"error": "Нет прав отправлять в группу этого контрагента"}
    if kind == "debt" and bound and want and (bound.get("coll"), bound.get("id")) != (want.get("coll"), str(want.get("id"))):
        return 400, {"error": f"Группа закреплена за другим контрагентом: {bound.get('name')}"}
    text = str(body.get("text") or "").strip()
    if not text:
        return 400, {"error": "Пустое сообщение"}
    if len(text) > 12000:
        return 400, {"error": "Сообщение слишком длинное"}
    try:
        tg_req(store, "sendMessage", {"chat_id": int(chat), "text": text[:4000], "disable_web_page_preview": True}, timeout=20)
        if len(text) > 4000:
            tg_send(store, int(chat), text[4000:])
    except Exception as e:  # noqa: BLE001
        msg = str(e)
        if "chat not found" in msg or "kicked" in msg or "not a member" in msg:
            tg_group_del(store, chat); msg = "Бота удалили из этой группы — добавьте его снова"
        return 502, {"error": "Telegram: " + msg}
    party = body.get("party") if isinstance(body.get("party"), dict) else None
    if party and party.get("coll") in ("suppliers", "customers") and party.get("id"):
        groups[chat]["party"] = {"coll": party["coll"], "id": str(party["id"])[:40], "name": str(party.get("name") or "")[:120]}
        store.set_meta("tg_groups", groups)
    log_ = store.meta("tg_sent", []) or []
    log_.append({"ts": time.time(), "user": me["name"], "chat": chat, "title": groups[chat]["title"], "kind": kind,
                 "party": (party or {}).get("name", ""), "text": text[:300]})
    store.set_meta("tg_sent", log_[-300:])
    return 200, {"ok": True}


def tg_handle(store, msg):
    chat = msg.get("chat") or {}
    cid = str(chat.get("id") or "")
    if not cid:
        return
    if chat.get("type") in ("group", "supergroup"):
        t = str(msg.get("text") or "").strip().split(" ")[0].split("@")[0].lower()
        if msg.get("new_chat_members") and any((m.get("username") or "") == (TG["me"] or {}).get("username") for m in msg["new_chat_members"]):
            return tg_group_add(store, chat)
        if t in ("/bind", "/start", "/connect"):
            tg_group_add(store, chat)
            return tg_send(store, cid, "Группа добавлена в программу учёта. Отправка заработает после подтверждения администратором.")
        if t == "/unbind":
            link = tg_links(store).get(str((msg.get("from") or {}).get("id")))
            u = tg_user(store, link["uid"]) if link else None
            if not u or "set:server" not in store.perms(u["role"]):
                return tg_send(store, cid, "Отключить группу может только администратор программы.")
            tg_group_del(store, cid)
            return tg_send(store, cid, "Группа отключена от программы.")
        if chat.get("title") and cid in tg_groups(store) and tg_groups(store)[cid].get("title") != chat.get("title"):
            tg_group_add(store, chat)
        return
    if chat.get("type") != "private":
        return
    text = str(msg.get("text") or msg.get("caption") or "").strip()
    links = tg_links(store)
    link = links.get(cid)
    cmd, _, arg = text.partition(" ")
    cmd = cmd.split("@")[0].lower()
    code = (arg if cmd == "/start" else text).strip().upper()
    if code and len(code) == 6 and code in TG_CODES:
        with TG_LOCK:
            uid, exp = TG_CODES.pop(code)
        u = tg_user(store, uid)
        if exp < time.time() or not u or not u["active"]:
            return tg_send(store, cid, "Код устарел. Получите новый в программе: Мой профиль → Telegram.")
        links = {k: v for k, v in tg_links(store).items() if v.get("uid") != uid}
        frm = msg.get("from") or {}
        links[cid] = {"uid": uid, "name": " ".join(x for x in (frm.get("first_name"), frm.get("last_name")) if x) or frm.get("username") or "",
                      "since": time.time(), "notify": True}
        store.set_meta("tg_links", links)
        return tg_send(store, cid, f"Готово! Вы вошли как {u['name']} ({u['login']}).\n\n{TG_HELP}")
    u = tg_user(store, link["uid"]) if link else None
    if not u or not u["active"]:
        return tg_send(store, cid, "Здравствуйте! Это бот программы учёта Mobiline West.\nЧтобы пользоваться им, привяжите аккаунт: "
                                   "в программе откройте «Мой профиль» → «Telegram» → «Привязать» и отправьте сюда полученный код.")
    perms = store.perms(u["role"])
    see_money = "see:money" in perms
    if cmd in ("/start", "/help"):
        return tg_send(store, cid, f"{u['name']}, чем помочь?\n\n{TG_HELP}")
    if cmd == "/unlink":
        links.pop(cid, None); store.set_meta("tg_links", links)
        return tg_send(store, cid, "Аккаунт отвязан. Чтобы снова пользоваться ботом, привяжите его в программе.")
    if cmd == "/notify":
        link["notify"] = not link.get("notify"); links[cid] = link; store.set_meta("tg_links", links)
        return tg_send(store, cid, "Утренняя сводка в 9:00 — " + ("включена" if link["notify"] else "выключена") + ".")
    if cmd == "/dolg":
        if not see_money:
            return tg_send(store, cid, "Суммы долгов недоступны для вашей роли.")
        rows, total, cnt = bot_debtors(store, arg)
        if not rows:
            return tg_send(store, cid, "Долгов нет." if not arg else f"По запросу «{arg}» долгов не найдено.")
        lines = [f"{i + 1}. {r['customer']} — {money(r['debt'])}" + (f" (с {fdate(r['oldest'])}, {r['days']} дн.)" if r["oldest"] else "") for i, r in enumerate(rows)]
        return tg_send(store, cid, (f"Должники: {cnt}, всего {money(total)} сум\n\n" if not arg else "") + "\n".join(lines))
    if cmd == "/ostatki":
        if "view:rep:stock" not in perms:
            return tg_send(store, cid, "Остатки недоступны для вашей роли.")
        rows, cnt = bot_stock(store, arg)
        if not rows:
            return tg_send(store, cid, "Ничего не найдено на складе.")
        return tg_send(store, cid, f"Остатки ({cnt}):\n" + "\n".join(f"• {r['item']} — {r['good']:g} {r['unit']}" + (f", брак {r['defect']:g}" if r["defect"] else "") for r in rows)
                       + ("\n…" if cnt > len(rows) else ""))
    if cmd == "/docs":
        rows = bot_docs(store, query=arg, types=doc_scope(perms))
        return tg_send(store, cid, "Последние документы:\n" + "\n".join(f"• {fdate(r['date'])} {r['doc']} — {r['party']}" + (f" — {money(r['total'])}" if see_money and r["total"] else "") for r in rows) if rows else "Документов нет.")
    if cmd == "/svodka":
        return tg_send(store, cid, tg_summary_text(store, see_money))
    if str((msg.get("document") or {}).get("file_name") or "").lower().endswith((".xlsx", ".xls")):
        if "set:server" not in perms:
            return tg_send(store, cid, "Прайс-листы может загружать только администратор.")
        return tg_send(store, cid, tg_price_file(store, msg))
    if not text:
        return tg_send(store, cid, "Файлы удобнее отправлять ИИ-агенту в программе (кнопка 📎).\n\n" + TG_HELP)
    if cmd.startswith("/"):
        return tg_send(store, cid, TG_HELP)
    if "ai:use" not in perms:
        return tg_send(store, cid, "ИИ-агент недоступен для вашей роли.\n\n" + TG_HELP)
    tg_req(store, "sendChatAction", {"chat_id": cid, "action": "typing"}, timeout=10)
    tg_send(store, cid, tg_ai(store, u, cid, text, see_money))


def tg_summary_text(store, see_money):
    s = bot_summary(store)
    t = f"Сводка на {fdate(s['date'])}\nДокументов сегодня: {s['documents']}\nОткрытых заказ-нарядов: {s['open_jobs']}"
    if see_money:
        t += (f"\nОплаты от покупателей: {money(s['customer_payments'])}\nПродажи и работы: {money(s['sales_and_jobs'])}"
              f"\nДолг покупателей всего: {money(s['total_receivable'])} ({s['debtors']})\nПросрочено > 30 дней: {s['overdue_30_count']} на {money(s['overdue_30_sum'])}")
        if s["top_debtors"]:
            t += "\n\nКрупнейшие должники:\n" + "\n".join(f"• {r['customer']} — {money(r['debt'])}" for r in s["top_debtors"])
    return t


TG_TOOLS = [
    {"name": "debtors", "description": "Должники: долг каждого покупателя, дата самого старого долга, последняя оплата. query — часть названия или ИНН.",
     "input_schema": {"type": "object", "properties": {"query": {"type": "string"}, "min_days": {"type": "integer"}}}, "money": True},
    {"name": "stock", "description": "Остатки товаров на складе (годные и брак). query — часть названия.", "input_schema": {"type": "object", "properties": {"query": {"type": "string"}}}},
    {"name": "documents", "description": "Последние документы; type — " + ", ".join(f"{k} ({v})" for k, v in DOC_NAME.items()) + "; query — контрагент или номер.",
     "input_schema": {"type": "object", "properties": {"type": {"type": "string"}, "query": {"type": "string"}, "limit": {"type": "integer"}}}},
    {"name": "summary", "description": "Сводка за день: оплаты, продажи, должники, просрочка, открытые заказ-наряды.", "input_schema": {"type": "object", "properties": {"date": {"type": "string", "description": "ГГГГ-ММ-ДД"}}}, "money": True},
]


def tg_tools_for(P):
    """Инструменты бота, доступные роли."""
    rights = {"debtors": "see:money" in P, "summary": "see:money" in P, "stock": "view:rep:stock" in P, "documents": doc_scope(P) != set()}
    return [{k: v for k, v in t.items() if k != "money"} for t in TG_TOOLS if rights.get(t["name"])]


def tg_tool(store, name, a, see_money, P):
    if name == "debtors":
        rows, total, cnt = bot_debtors(store, str(a.get("query") or ""), int(num(a.get("min_days"))), 30)
        return {"debtors_count": cnt, "total": total, "rows": rows}
    if name == "stock":
        rows, cnt = bot_stock(store, str(a.get("query") or ""), 40)
        return {"found": cnt, "rows": rows}
    if name == "documents":
        rows = bot_docs(store, str(a.get("type") or ""), str(a.get("query") or ""), max(1, min(30, int(num(a.get("limit")) or 10))), types=doc_scope(P))
        if not see_money:
            for r in rows: r.pop("total", None)
        return rows
    if name == "summary":
        return bot_summary(store, str(a.get("date") or "") or None)
    return {"error": "нет такого инструмента"}


def tg_ai(store, u, cid, text, see_money):
    st = ai_status(store)
    if not (st["sdk"] and st["hasKey"] and st["enabled"]):
        return "ИИ-агент на сервере не настроен (нет ключа Claude API).\n\n" + TG_HELP
    now = time.time()
    calls = [t for t in AI_CALLS.get(u["id"], []) if now - t < 60]
    if len(calls) >= 20:
        return "Слишком много вопросов подряд. Подождите минуту."
    AI_CALLS[u["id"]] = calls + [now]
    P = store.perms(u["role"])
    tools = tg_tools_for(P)
    company = store.settings().get("company") or "Mobiline West"
    system = (f"Ты — ИИ-агент программы учёта фирмы «{company}» (Узбекистан) в Telegram. Пользователь: {u['name']}. Сегодня {datetime.now():%d.%m.%Y}. "
              "Отвечай на языке вопроса (русский или узбекский), коротко, простым текстом без Markdown и таблиц — это Telegram. "
              "Цифры бери только из инструментов, ничего не придумывай. Суммы — в сумах, с пробелами между тысячами. "
              "Создавать и менять документы здесь нельзя — для этого предложи открыть программу." + ("" if see_money else " Суммы денег этому пользователю не показывай."))
    hist = TG_HIST.get(cid, [])[-8:]
    msgs = hist + [{"role": "user", "content": text}]
    answer = ""
    for _ in range(6):
        code, r = ai_raw(store, st, system, tools, msgs)
        if code != 200:
            return "ИИ-агент: " + str(r.get("error") or "ошибка")
        content = r["content"]
        msgs.append({"role": "assistant", "content": content})
        answer = "\n".join(b.get("text", "") for b in content if b.get("type") == "text").strip() or answer
        calls = [b for b in content if b.get("type") == "tool_use"]
        if r["stop_reason"] != "tool_use" or not calls:
            break
        res = []
        for c in calls:
            try:
                if c["name"] not in {t["name"] for t in tools}:
                    raise PermissionError("инструмент недоступен для роли пользователя")
                out = tg_tool(store, c["name"], c.get("input") or {}, see_money, P)
            except Exception as e:  # noqa: BLE001
                out = {"error": str(e)}
            res.append({"type": "tool_result", "tool_use_id": c["id"], "content": json.dumps(out, ensure_ascii=False)[:50000]})
        msgs.append({"role": "user", "content": res})
    answer = answer or "Не получилось ответить, попробуйте переформулировать."
    TG_HIST[cid] = (hist + [{"role": "user", "content": text}, {"role": "assistant", "content": answer}])[-8:]
    return answer


def tg_daily(store):
    now = datetime.now()
    if now.hour < 9 or store.meta("tg_daily", "") == now.strftime("%Y-%m-%d"):
        return
    store.set_meta("tg_daily", now.strftime("%Y-%m-%d"))
    for cid, link in tg_links(store).items():
        u = tg_user(store, link.get("uid"))
        if link.get("notify") and u and u["active"]:
            tg_send(store, cid, "Доброе утро! " + tg_summary_text(store, "see:money" in store.perms(u["role"])))


def tg_loop(store):
    offset = None
    while True:
        cfg = tg_cfg(store)
        if not cfg.get("token") or cfg.get("enabled", True) is False:
            TG.update(me=None, error=None); time.sleep(5); continue
        try:
            if TG["tok"] != cfg["token"]:
                TG.update(me=None, tok=cfg["token"]); offset = None
            if not TG["me"]:
                TG["me"] = tg_req(store, "getMe", timeout=15)
                tg_req(store, "setMyCommands", {"commands": [{"command": c, "description": d} for c, d in (
                    ("dolg", "Должники"), ("ostatki", "Остатки на складе"), ("docs", "Последние документы"), ("svodka", "Сводка за сегодня"),
                    ("notify", "Утренняя сводка вкл/выкл"), ("help", "Помощь"))]}, timeout=15)
                log("Telegram-бот подключён: @" + str(TG["me"].get("username")))
            ups = tg_req(store, "getUpdates", {"timeout": 25, "offset": offset, "allowed_updates": ["message", "my_chat_member"]}, timeout=40)
            TG.update(error=None, ok=time.time())
            for up in ups:
                offset = up["update_id"] + 1
                m = up.get("message")
                if m:
                    threading.Thread(target=tg_safe, args=(store, m), daemon=True).start()
                if up.get("my_chat_member"):
                    try:
                        tg_member(store, up["my_chat_member"])
                    except Exception as e:  # noqa: BLE001
                        log("tg member:", e)
            tg_daily(store)
        except Exception as e:  # noqa: BLE001
            if TG["error"] != str(e):
                log("Telegram:", e)
            TG["error"] = str(e); time.sleep(15)


def tg_safe(store, m):
    try:
        tg_handle(store, m)
    except Exception as e:  # noqa: BLE001
        log("tg:", e)
        try:
            tg_send(store, (m.get("chat") or {}).get("id"), "Не получилось выполнить команду. Попробуйте позже.")
        except Exception:  # noqa: BLE001
            pass


class Guard:
    """Ограничение перебора паролей: отдельно по адресу и по логину. Попытка засчитывается до проверки пароля."""
    LIMITS = {"ip": (8, 300), "login": (10, 60)}

    def __init__(self):
        self.lock = threading.Lock()
        self.d = {}                                    # ключ -> [попыток, заблокирован до, последняя]

    def reset(self):
        with self.lock:
            self.d.clear()

    def take(self, *keys):
        """0 — можно пробовать, иначе сколько секунд ждать."""
        now = time.time()
        with self.lock:
            if len(self.d) > 5000:
                self.d = {k: v for k, v in self.d.items() if now - v[2] < 3600}
            for k in keys:
                e = self.d.get(k)
                if e and e[1] > now:
                    return int(e[1] - now) + 1
            for k in keys:
                e = self.d.setdefault(k, [0, 0, now])
                if now - e[2] > 3600:
                    e[0] = 0
                e[0] += 1
                e[2] = now
                limit, pause = self.LIMITS[k[0]]
                if e[0] >= limit:
                    e[1] = now + (pause if k[0] == "ip" or e[0] < 3 * limit else 300)
                    if k[0] == "ip":
                        e[0] = 0
        return 0

    def ok(self, ip, login=None):
        """Вход удался: свой счётчик логина обнуляется, по адресу — только возвращается эта попытка."""
        with self.lock:
            if login:
                self.d.pop(("login", login), None)
            e = self.d.get(("ip", ip))
            if e:
                e[0] = max(0, e[0] - 1) if e[0] else 0
                e[1] = 0


GUARD = Guard()
RASTER = {b"\x89PNG\r\n\x1a\n": "image/png", b"\xff\xd8\xff": "image/jpeg", b"GIF87a": "image/gif", b"GIF89a": "image/gif"}


def raster_type(data):
    """Тип картинки по содержимому (не по словам отправителя); None — открывать в окне нельзя."""
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return next((t for sig, t in RASTER.items() if data.startswith(sig)), None)


def is_this_computer(ip):
    return ip in ("127.0.0.1", "::1") or ip in netsec.local_ips()


CHAT_QUOTA_USER, CHAT_QUOTA_ALL = 1_000_000_000, 5_000_000_000


def make_handler(store):
    class H(BaseHTTPRequestHandler):
        server_version = "MobilineUchet"
        timeout = 120                                  # зависшее соединение не держит поток вечно
        sys_version = ""
        def log_message(self, *a):
            pass

        def send_slow(self, job):
            """Долгая работа: пока она идёт, браузер получает пробелы и не обрывает ожидание; ошибка — в поле error."""
            box = []

            def work():
                try:
                    box.append(job())
                except Exception as e:  # noqa: BLE001
                    box.append((500, {"error": f"Ошибка сервера: {type(e).__name__}"}))
            t = threading.Thread(target=work, daemon=True)
            t.start()
            t.join(20)
            if not t.is_alive():
                return self.send(*box[0])
            self.begin_slow()
            try:
                while t.is_alive():
                    self.wfile.write(b" ")
                    self.wfile.flush()
                    t.join(10)
                self.wfile.write(json.dumps(box[0][1], ensure_ascii=False).encode("utf-8"))
            except OSError:
                pass                                        # страницу закрыли — работа закончится сама
            return None

        def begin_slow(self):
            """Заголовки ответа без длины: тело придёт позже, конец — закрытие соединения."""
            self.close_connection = True
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Connection", "close")
            self.end_headers()

        def send(self, code, body, ctype="application/json; charset=utf-8", cookie=None):
            if isinstance(body, (dict, list)):
                body = json.dumps(body, ensure_ascii=False)
            if isinstance(body, str):
                body = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
            self.send_header("X-Copyright", "(c) 2025-2026 OOO Mobiline West. All rights reserved.")
            if cookie is not None:
                self.send_header("Set-Cookie", f"{self.cookie_name()}={cookie}; Path=/; HttpOnly; SameSite=Strict" + ("; Secure" if self.secure() else "")
                                 + ("; Max-Age=0" if cookie == "" else f"; Max-Age={SESSION_TTL}"))
            self.end_headers()
            self.wfile.write(body)

        def secure(self):
            return isinstance(self.connection, ssl.SSLSocket)

        def cookie_name(self):
            return "sids" if self.secure() else "sid"     # куки общие для портов — по HTTPS своё имя

        def token(self):
            for part in (self.headers.get("Cookie") or "").split(";"):
                k, _, v = part.strip().partition("=")
                if k == self.cookie_name(): return v
            return ""

        def user(self):
            return store.session_user(self.token())

        def origin_ok(self, origin):
            """Подпись Face ID принимаем только для того адреса, по которому пришёл запрос (https://имя:порт)."""
            host = (self.headers.get("Host") or "").lower()
            return bool(host) and origin.lower() == "https://" + host

        def me_payload(self, me):
            return {"user": me, "roles": store.roles()}

        def length(self):
            try:
                return int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return -1

        def body(self, limit=50_000_000):
            length = self.length()
            if not 0 <= length <= limit:
                self.close_connection = True
                return None
            try:
                return json.loads(self.rfile.read(length) or b"{}")
            except json.JSONDecodeError:
                return None

        def chat_upload(self):
            me = self.user()
            if not me:
                return self.send(401, {"error": "auth"})
            from urllib.parse import unquote
            self.close_connection = True               # при отказе тело не читаем
            room = unquote(self.headers.get("X-Room") or "")
            name = os.path.basename(unquote(self.headers.get("X-File-Name") or "file")).strip()[:200] or "file"
            ftype = (self.headers.get("Content-Type") or "application/octet-stream").split(";")[0].strip()[:100]
            length = self.length()
            if not store.chat_room_ok(room, me["id"]):
                return self.send(403, {"error": "Нет доступа"})
            if not 0 < length <= CHAT_MAX:
                return self.send(400, {"error": f"Файл пустой или больше {CHAT_MAX // 1_000_000} МБ"})
            with store.lock:
                mine, total = store.db.execute("SELECT COALESCE(SUM(CASE WHEN user_id=? THEN fsize END),0), COALESCE(SUM(fsize),0) "
                                               "FROM chat WHERE file IS NOT NULL AND deleted=0", (me["id"],)).fetchone()
            if mine + length > CHAT_QUOTA_USER or total + length > CHAT_QUOTA_ALL:
                return self.send(400, {"error": "Закончилось место для файлов чата — удалите старые файлы"})
            data = self.rfile.read(length)
            fid = secrets.token_hex(16)
            CHAT_DIR.mkdir(parents=True, exist_ok=True)
            (CHAT_DIR / fid).write_bytes(data)
            text = unquote(self.headers.get("X-Text") or "")[:2000]
            mid = store.chat_add(room, me["id"], text, {"id": fid, "name": name, "size": length, "type": ftype})
            return self.send(200, {"ok": True, "id": mid})

        def upload_price(self):
            me = self.user()
            if not me:
                return self.send(401, {"error": "auth"})
            if "set:server" not in store.perms(me["role"]):
                return self.send(403, {"error": "Загружать прайсы может администратор"})
            from urllib.parse import unquote
            name = os.path.basename(unquote(self.headers.get("X-File-Name") or "")).strip()
            if not re.search(r"\.xlsx?$", name, re.I) or name.startswith("~$"):
                return self.send(400, {"error": "Нужен файл Excel (.xlsx или .xls)"})
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 < length <= 80_000_000:
                return self.send(400, {"error": "Файл пустой или больше 80 МБ"})
            data = self.rfile.read(length)
            try:
                d = save_price(store, name, data)
            except ValueError as e:
                return self.send(400, {"error": str(e)})
            threading.Thread(target=rebuild_catalog, args=(store, True), daemon=True).start()
            log("Загружен прайс:", name, "от", me["login"])
            return self.send(200, {"ok": True, "file": name, "dir": str(d)})

        def do_GET(self):
            u = urlparse(self.path)
            if u.path in ("/", "/index.html", "/Vzaimoraschety.html"):
                return self.send(200, HTML.read_bytes(), "text/html; charset=utf-8")
            if u.path == "/katalog.js":
                if not self.user():                      # цены — только вошедшим
                    return self.send(401, b"", "application/javascript")
                f = KATALOG
                base = f.read_bytes() if f.exists() else b"window.KATALOG=null;"
                extra = tg_prices.katalog_patch(store.meta("tgprices", {})).encode("utf-8")
                if f.exists() or extra:
                    return self.send(200, base + extra, "application/javascript; charset=utf-8")
                return self.send(404, b"", "application/javascript")
            if u.path == "/api/ping":
                return self.send(200, {"ok": True, "auth": True})
            if u.path in STATIC:
                f = HTML.parent / u.path.lstrip("/")
                return self.send(200, f.read_bytes(), STATIC[u.path]) if f.exists() else self.send(404, b"", "text/plain")
            if u.path == "/ca.crt":
                der = netsec.ca_der(CERT_DIR)
                if not der:
                    return self.send(404, {"error": "HTTPS не настроен"})
                self.send_response(200)
                self.send_header("Content-Type", "application/x-x509-ca-cert")
                self.send_header("Content-Disposition", 'attachment; filename="uchet-mobiline-ca.crt"')
                self.send_header("Content-Length", str(len(der)))
                self.end_headers(); self.wfile.write(der)
                return
            if u.path == "/api/secure":
                return self.send(200, {"crypto": netsec.HAVE_CRYPTO, "https": HTTPS_PORT, "http": HTTP_PORT, "name": netsec.MDNS_NAME,
                                       "names": netsec.host_names([store.settings().get("pubHost") or ""]), "ips": netsec.local_ips()})
            me = self.user()
            if u.path == "/api/passkey/list" and me:
                return self.send(200, [{"id": k["id"], "name": k["name"], "created": k["created"], "used": k["used"], "rp": k["key"].get("rp")} for k in store.pk_list(me["id"])])
            if u.path == "/api/me":
                return self.send(200, self.me_payload(me)) if me else self.send(401, {"setup": not store.has_users()})
            if not me:
                return self.send(401, {"error": "auth"})
            if u.path == "/api/roles":
                return self.send(200, {"roles": store.roles()})
            if u.path == "/api/users":
                return self.send(200, store.users()) if me["role"] == "admin" else self.send(403, {"error": "Нет прав"})
            if u.path == "/api/all":
                return self.send(200, store.for_role(store.all(), store.perms(me["role"])))
            if u.path == "/api/changes":
                q = parse_qs(u.query)
                since = int((q.get("since") or ["0"])[0] or 0)
                wait = min(25.0, num((q.get("wait") or ["0"])[0]))
                res = store.changes(since, wait)
                if wait and not self.user():              # пока ждали, пользователя отключили или сменили пароль
                    return self.send(401, {"error": "auth"})
                res = store.for_role(res, store.perms(self.user()["role"] if wait else me["role"]))
                res["kat"] = store.kat_ver
                res["uv"] = getattr(store, "users_ver", 0)
                res["chat"] = store.chat_ver
                return self.send(200, res)
            if u.path == "/api/chat/users":
                return self.send(200, [{"id": x["id"], "name": x["name"], "role": x["role"]} for x in store.users() if x.get("active", True)])
            if u.path == "/api/chat/list":
                q = parse_qs(u.query); g = lambda k: (q.get(k) or [""])[0]  # noqa: E731
                room = g("room") or None
                if room and not store.chat_room_ok(room, me["id"]):
                    return self.send(403, {"error": "Нет доступа"})
                ev = int(g("ev") or 0)
                return self.send(200, {"ev": store.chat_ver, "msgs": store.chat_list(me["id"], int(g("after") or 0), room, int(g("before") or 0) or None, min(500, int(g("limit") or 200))),
                                       "dels": [i for v, i in store.chat_dels if v > ev] if ev else []})
            if u.path.startswith("/api/planimg/"):
                if not store.perms(me["role"]) & {"view:kp", "kp:edit", "kp:del"}:
                    return self.send(403, {"error": "Нет доступа"})
                data = store.plan_get(u.path.rsplit("/", 1)[1])
                return self.send(200, data, "image/jpeg") if data else self.send(404, {"error": "Нет такого листа"})
            if u.path.startswith("/api/chat/file/"):
                fid = u.path.rsplit("/", 1)[1]
                r = store.chat_file(fid) if re.fullmatch(r"[0-9a-f]{32}", fid) else None
                if not r or not store.chat_room_ok(r[0], me["id"]) or not (CHAT_DIR / fid).exists():
                    return self.send(404, {"error": "Файл не найден"})
                from urllib.parse import quote
                data = (CHAT_DIR / fid).read_bytes()
                image = raster_type(data)
                inline = bool(image) and "dl" not in parse_qs(u.query)
                self.send_response(200)
                self.send_header("Content-Type", image if inline else "application/octet-stream")
                self.send_header("Content-Security-Policy", "sandbox; default-src 'none'")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Content-Disposition", f"{'inline' if inline else 'attachment'}; filename*=UTF-8''{quote(r[1] or 'file')}")
                self.send_header("Cache-Control", "private, max-age=86400")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(data)
                return
            if u.path == "/api/tg/groups" and me:
                P = store.perms(me["role"])
                if not any(p in P for k in ("order", "debt") for p in TG_KINDS[k]):
                    return self.send(403, {"error": "Нет прав"})
                sent = [m for m in store.meta("tg_sent", []) or [] if "see:money" in P or m.get("kind") == "order"]
                return self.send(200, {"groups": [{"chat": k, **v} for k, v in sorted(tg_groups(store).items(), key=lambda x: str(x[1].get("title")).lower())],
                                       "sent": sent[-50:][::-1]})
            if u.path == "/api/tg/status" and me:
                return self.send(200, tg_status(store, me))
            if u.path == "/api/ai/status":
                return self.send(200, ai_status(store))
            if u.path == "/api/prices/status" and me:
                res = tg_prices_status(store)
                if "set:server" not in store.perms(me["role"]):
                    res["kss"].pop("error", None)                  # в тексте ошибки бывает путь на сервере
                return self.send(200, res)
            if u.path == "/api/status":
                if "set:server" not in store.perms(me["role"]):
                    return self.send(403, {"error": "Нет прав"})
                return self.send(200, {"backup": store.meta("backup"), "rates": store.meta("rates"), "catalog": store.meta("catalog"),
                                       "ai": ai_status(store), "here": str(HERE), "db": str(Path(store.path).resolve())})
            self.send(404, {"error": "not found"})

        def pdf_upload(self, path):
            """PDF до 100 МБ: сначала право и место в очереди, только потом читаем тело."""
            refuse = None
            old, who = path == "/api/pdfold", self.user()["id"]
            if not old and "kp:edit" not in store.perms(self.user()["role"]):
                refuse = 403, "Нет прав"
            elif old and who in OLD_BUSY:
                refuse = 503, "Ваш предыдущий файл ещё читается — повторите через минуту"
            elif not PDF_QUEUE.acquire(blocking=False):
                refuse = 503, "Сервер ещё читает предыдущие файлы — повторите через минуту"
            if refuse:
                self.close_connection = True
                if 0 <= self.length() <= 1_000_000:        # маленькое тело дочитываем, чтобы отказ дошёл до браузера
                    self.rfile.read(self.length())
                return self.send(refuse[0], {"error": refuse[1]})
            held = [True]
            if old:
                OLD_BUSY.add(who)

            def done():
                if held.pop() if held else False:
                    PDF_QUEUE.release()
                    if old:
                        OLD_BUSY.discard(who)
            running = False
            try:
                body = self.body(OLD_MAX * 4 // 3 + 1000 if old else 140_000_000)
                if not isinstance(body, dict):
                    return self.send(400, {"error": "bad json"})

                def job():
                    try:
                        return pdf_job(path[len("/api/pdf"):], body, queued=True)
                    finally:
                        done()                             # место свободно, когда закончена работа, а не соединение
                running = True
                return self.send_slow(job)
            finally:
                if not running:
                    done()

        def do_POST(self):
            path = urlparse(self.path).path
            if path == "/api/prices/upload":                 # файл Excel без JSON-обёртки
                return self.upload_price()
            if path == "/api/chat/file":
                return self.chat_upload()
            if path in ("/api/setup", "/api/login", "/api/logout", "/api/passkey/login/begin", "/api/passkey/login/finish"):
                body = self.body(100_000)                 # без входа — только маленькие запросы
            elif not self.user():
                self.close_connection = True
                return self.send(401, {"error": "auth"})
            elif path in PDF_ROUTES:
                return self.pdf_upload(path)
            else:
                body = self.body()
            if not isinstance(body, dict):
                return self.send(400, {"error": "bad json"})
            ip = self.client_address[0]
            if path == "/api/setup":                      # первый администратор — только пока нет пользователей
                if store.has_users():
                    return self.send(403, {"error": "Администратор уже создан"})
                if not is_this_computer(ip):
                    return self.send(403, {"error": "Первого администратора создайте на самом компьютере-сервере"})
                err = store.save_user({"login": body.get("login"), "name": body.get("name"), "role": "admin", "password": body.get("password")})
                if err: return self.send(400, {"error": err})
                uid = store.check_login(body.get("login"), body.get("password"))
                tok = store.new_session(uid)
                return self.send(200, self.me_payload(store.session_user(tok)), cookie=tok)
            if path == "/api/login":
                login = str(body.get("login") or "").strip().lower()[:80]
                wait = GUARD.take(("ip", ip), *([] if is_this_computer(ip) else [("login", login)]))
                if wait:
                    return self.send(429, {"error": f"Слишком много попыток. Подождите {wait // 60 + 1} мин."})
                uid = store.check_login(body.get("login"), str(body.get("password") or ""))
                if not uid:
                    time.sleep(0.7)
                    return self.send(401, {"error": "Неверный логин или пароль"})
                GUARD.ok(ip, login)
                tok = store.new_session(uid)
                return self.send(200, self.me_payload(store.session_user(tok)), cookie=tok)
            if path == "/api/logout":
                store.end_session(self.token())
                return self.send(200, {"ok": True}, cookie="")
            if path == "/api/passkey/login/begin":
                login = str(body.get("login") or "").strip().lower()
                keys = [k for k in store.pk_list() if k["active"] and (not login or k["login"].lower() == login)]
                ch = netsec.new_challenge(); chal_put(ch, None)
                return self.send(200, {"challenge": ch, "allow": [k["id"] for k in keys] if login else [], "any": bool(keys)})
            if path == "/api/passkey/login/finish":
                if GUARD.take(("ip", ip)):
                    return self.send(429, {"error": "Слишком много попыток. Подождите несколько минут."})
                k = store.pk_get(str(body.get("id") or ""))
                try:
                    if not k or not k["active"]:
                        raise netsec.WebAuthnError("Это устройство не подключено к входу по Face ID. Войдите паролем и добавьте его в профиле.")
                    ch = netsec.json.loads(netsec.unb64u(body.get("clientDataJSON"))).get("challenge")
                    if not chal_take(ch, None):
                        raise netsec.WebAuthnError("Запрос устарел — попробуйте ещё раз")
                    cnt = netsec.login_finish(body, k["key"], ch, self.origin_ok)
                except (netsec.WebAuthnError, ValueError, KeyError, TypeError) as e:
                    return self.send(401, {"error": str(e) or "Вход не выполнен"})
                GUARD.ok(ip)
                store.pk_used(k["id"], cnt)
                tok = store.new_session(k["user"])
                log("Вход по Face ID / Windows Hello:", k["login"], "с", ip)
                return self.send(200, self.me_payload(store.session_user(tok)), cookie=tok)
            me = self.user()
            if not me:
                return self.send(401, {"error": "auth"})
            if path == "/api/sync":
                try:
                    res = store.sync(body.get("puts") or [], body.get("dels") or [], me["role"])
                except Exception as e:  # noqa: BLE001 — без ответа программа показывала бы «нет связи»
                    log("Ошибка сохранения:", type(e).__name__, str(e)[:300])
                    return self.send(500, {"error": "Сервер не смог сохранить"})
                return self.send(200, res)
            if path == "/api/ai":
                if "ai:use" not in store.perms(me["role"]):
                    return self.send(403, {"error": "Помощник недоступен для вашей роли"})
                if deep_request(body) and "kp:edit" not in store.perms(me["role"]):
                    return self.send(403, {"error": "Чтение проектов доступно тем, кто ведёт сметы"})
                started = [0.0]
                def ping():
                    if time.time() - started[0] < 5:
                        return
                    if not started[0]:
                        self.begin_slow()
                    started[0] = time.time()
                    self.wfile.write(b" "); self.wfile.flush()
                code, res = ai_call(store, me, body, ping)
                if not started[0]:
                    return self.send(code, res)
                self.wfile.write(json.dumps(res, ensure_ascii=False).encode("utf-8"))   # статус уже 200, ошибка — в поле error
                return None
            if path == "/api/selfcheck":
                if me["role"] != "admin":
                    return self.send(403, {"error": "Нет прав"})
                return self.send_slow(lambda: (200, self_check(store)))
            if path in ("/api/planimg", "/api/planimg/del"):
                if "kp:edit" not in store.perms(me["role"]):
                    return self.send(403, {"error": "Нет прав"})
                if path == "/api/planimg":
                    return self.send(*plan_upload(store, body))
                store.plan_del(str(body.get("id") or ""))
                return self.send(200, {"ok": True})
            if path in ("/api/tg/link", "/api/passkey/reg/begin") and store.session_age(self.token()) > 900:
                return self.send(403, {"error": "Для безопасности выйдите из программы, войдите паролем и повторите"})
            if path == "/api/tg/link":
                code = tg_link_code(me)
                bot = tg_status(store, me)["bot"]
                return self.send(200, {"code": code, "bot": bot, "url": f"https://t.me/{bot}?start={code}"})
            if path == "/api/tg/send":
                code, res = tg_post(store, me, body)
                return self.send(code, res)
            if path == "/api/tg/assign":
                if not any(p in store.perms(me["role"]) for k in ("order", "debt") for p in TG_KINDS[k]):
                    return self.send(403, {"error": "Нет прав"})
                g = tg_groups(store); c = str(body.get("chat") or "")
                if c not in g:
                    return self.send(400, {"error": "Группа не найдена"})
                pt = body.get("party") if isinstance(body.get("party"), dict) else None
                P = store.perms(me["role"])
                if not tg_party_allowed(P, pt) or not tg_party_allowed(P, g[c].get("party")):
                    return self.send(403, {"error": "Нет прав назначать группу этому контрагенту"})
                if pt and pt.get("coll") in ("suppliers", "customers") and pt.get("id"):
                    g[c]["party"] = {"coll": pt["coll"], "id": str(pt["id"])[:40], "name": str(pt.get("name") or "")[:120]}
                else:
                    g[c].pop("party", None)
                store.set_meta("tg_groups", g); return self.send(200, {"ok": True})
            if path == "/api/tg/groups/approve":
                if "set:server" not in store.perms(me["role"]):
                    return self.send(403, {"error": "Группу подтверждает администратор"})
                g = tg_groups(store); c = str(body.get("chat") or "")
                if c not in g:
                    return self.send(400, {"error": "Группа не найдена"})
                g[c]["approved"] = True
                store.set_meta("tg_groups", g); return self.send(200, {"ok": True})
            if path == "/api/tg/groups/del":
                if "set:server" not in store.perms(me["role"]):
                    return self.send(403, {"error": "Нет прав"})
                tg_group_del(store, body.get("chat")); return self.send(200, {"ok": True})
            if path == "/api/tg/unlink":
                store.set_meta("tg_links", {k: v for k, v in tg_links(store).items() if v.get("uid") != me["id"]})
                return self.send(200, {"ok": True})
            if path == "/api/tg/notify":
                links = tg_links(store)
                for v in links.values():
                    if v.get("uid") == me["id"]: v["notify"] = bool(body.get("on"))
                store.set_meta("tg_links", links)
                return self.send(200, {"ok": True})
            if path == "/api/tg/config":
                if "set:server" not in store.perms(me["role"]):
                    return self.send(403, {"error": "Нет прав"})
                cfg = tg_cfg(store)
                if body.get("token"):
                    t = str(body["token"]).strip()
                    if not re.fullmatch(r"\d{5,15}:[A-Za-z0-9_-]{30,60}", t):
                        return self.send(400, {"error": "Это не похоже на токен бота. Его выдаёт @BotFather: цифры, двоеточие и длинный код."})
                    cfg["token"] = t
                if body.get("removeToken"): cfg.pop("token", None)
                if "enabled" in body: cfg["enabled"] = bool(body["enabled"])
                store.set_meta("tg", cfg); TG.update(me=None, error=None)
                return self.send(200, {"ok": True})
            if path == "/api/roles":
                if me["role"] != "admin":
                    return self.send(403, {"error": "Права меняет только администратор"})
                err = store.save_roles(body.get("roles"))
                return self.send(400 if err else 200, {"error": err} if err else {"ok": True, "roles": store.roles()})
            if path == "/api/prices/kss":
                if "set:server" not in store.perms(me["role"]):
                    return self.send(403, {"error": "Обновлять каталог может администратор"})
                if not KSS_LOCK.locked():
                    threading.Thread(target=update_kss, args=(store,), daemon=True).start()
                    time.sleep(0.3)
                return self.send(200, tg_prices_status(store))
            if path in ("/api/prices/telegram", "/api/prices/manual", "/api/prices/forget"):
                if "set:server" not in store.perms(me["role"]):
                    return self.send(403, {"error": "Нет прав: цены обновляет администратор"})
                if path == "/api/prices/telegram":
                    err = update_tg_prices(store)
                    return self.send(400 if err else 200, {"error": err} if err else {"ok": True, **tg_prices_status(store)})
                with PRICE_LOCK:
                    if path == "/api/prices/manual":
                        data, n = tg_prices.add_manual(store.meta("tgprices", {}), body.get("source"), str(body.get("text") or "")[:200_000])
                        if not n:
                            return self.send(400, {"error": "Не нашлось строк с ценой. Пишите так: DS-2CD1043G0-I 35$"})
                    else:
                        data = store.meta("tgprices", {}) or {}
                        keep = [r for r in data.get("items", []) if r["src"] != body.get("src")]
                        n = len(data.get("items", [])) - len(keep)
                        data = {**data, "items": keep}
                    tg_prices_save(store, data)
                log("Цены вручную:", path.rsplit("/", 1)[-1], n, "от", me["login"])
                return self.send(200, {"ok": True, "count": n, **tg_prices_status(store)})
            if path in ("/api/backup/now", "/api/catalog/rebuild", "/api/rates/update", "/api/ai/config", "/api/dir/check"):
                if "set:server" not in store.perms(me["role"]):
                    return self.send(403, {"error": "Нет прав"})
                if path == "/api/backup/now":
                    err = backup_now(store, "вручную")
                elif path == "/api/catalog/rebuild":
                    err = rebuild_catalog(store, force=True)
                elif path == "/api/rates/update":
                    update_rates(store); r = store.meta("rates", {}) or {}; err = None if r.get("ok") else r.get("error")
                elif path == "/api/dir/check":
                    d = resolve_dir(body.get("path") or "")
                    try:
                        d.mkdir(parents=True, exist_ok=True); t = d / ".proverka"; t.write_text("ok"); t.unlink()
                        return self.send(200, {"ok": True, "path": str(d)})
                    except OSError as e:
                        return self.send(400, {"error": f"Папка {d} недоступна для записи: {e}"})
                else:
                    cfg = store.meta("ai", {}) or {}
                    if body.get("key"): cfg["key"] = str(body["key"]).strip()
                    if body.get("removeKey"): cfg.pop("key", None)
                    if "enabled" in body: cfg["enabled"] = bool(body["enabled"])
                    if body.get("model"): cfg["model"] = str(body["model"]).strip()
                    store.set_meta("ai", cfg); err = None
                return self.send(400 if err else 200, {"error": err} if err else {"ok": True})
            if path == "/api/passkey/reg/begin":
                ch = netsec.new_challenge(); chal_put(ch, me["id"])
                return self.send(200, {"challenge": ch, "user": {"id": netsec.b64u(me["id"].encode()), "name": me["login"], "displayName": me["name"]},
                                       "exclude": [k["id"] for k in store.pk_list(me["id"])], "crypto": netsec.HAVE_CRYPTO})
            if path == "/api/passkey/reg/finish":
                try:
                    ch = netsec.json.loads(netsec.unb64u(body.get("clientDataJSON"))).get("challenge")
                    if not chal_take(ch, me["id"]):
                        raise netsec.WebAuthnError("Запрос устарел — попробуйте ещё раз")
                    key = netsec.register_finish(body, ch, self.origin_ok)
                except (netsec.WebAuthnError, ValueError, KeyError, TypeError, IndexError) as e:
                    return self.send(400, {"error": str(e) or "Не удалось добавить устройство"})
                store.pk_add(me["id"], key, str(body.get("name") or "Устройство"))
                log("Добавлен вход по Face ID / Windows Hello:", me["login"], key["rp"])
                return self.send(200, {"ok": True})
            if path == "/api/passkey/delete":
                n = store.pk_delete(str(body.get("id") or ""), me["id"], me["role"] == "admin")
                return self.send(200 if n else 404, {"ok": bool(n)})
            if path == "/api/chat/send":
                room, text = str(body.get("room") or ""), str(body.get("text") or "").strip()[:8000]
                if not store.chat_room_ok(room, me["id"]) or not text:
                    return self.send(400, {"error": "Пустое сообщение или нет доступа"})
                return self.send(200, {"ok": True, "id": store.chat_add(room, me["id"], text)})
            if path == "/api/chat/delete":
                err = store.chat_delete(int(body.get("id") or 0), me)
                return self.send(400 if err else 200, {"error": err} if err else {"ok": True})
            if path in ("/api/kassa/send", "/api/kassa/check", "/api/kassa/config"):
                code, res = kassa_call(store, me, path, body)
                return self.send(code, res)
            if path == "/api/password":
                err = store.set_password(me["id"], body.get("old"), body.get("new"), self.token())
                return self.send(400 if err else 200, {"error": err} if err else {"ok": True})
            if path in ("/api/users", "/api/users/delete"):
                if me["role"] != "admin":
                    return self.send(403, {"error": "Нет прав"})
                err = store.save_user(body, me["id"], self.token()) if path == "/api/users" else store.delete_user(body.get("id"), me["id"])
                store.users_ver = getattr(store, "users_ver", 0) + 1
                store.notify()
                return self.send(400 if err else 200, {"error": err} if err else {"ok": True})
            self.send(404, {"error": "not found"})

    return H


def kassa_check_doc(store, perms, body):
    """Чек должен совпадать с сохранённым документом: (200, чек из записей базы) или (код, {error})."""
    with store.lock:
        d = store._get("docs", str(body.get("docId") or ""))
        coll = "services" if d and d.get("type") == "service" else "items"
        catalog = {}
        for (js,) in store.db.execute("SELECT json FROM obj WHERE coll=? AND deleted=0", (coll,)):
            o = json.loads(js); catalog[o.get("id")] = o
    if not d or d.get("type") not in ("sale", "cpay", "service"):
        return 400, {"error": "Документ не найден на сервере — сначала сохраните его"}
    if f"doc:{d['type']}" not in perms:
        return 403, {"error": "Нет прав пробивать чек по этому документу"}
    r2 = lambda x: round(x + 1e-9, 2)  # noqa: E731
    if d["type"] == "service":
        refs = [(w.get("serviceId"), num(w.get("qty")), num(w.get("price"))) for w in d.get("works") or []]
        lines = [((catalog.get(k) or {}).get("name") or "", q, pr) for k, q, pr in refs]
        priced = [(l[1], l[2]) for l in lines] + [(num(m.get("qty")), num(m.get("price"))) for m in d.get("materials") or [] if num(m.get("price")) > 0]
    else:
        refs = [(l.get("itemId"), num(l.get("qty")), num(l.get("price"))) for l in d.get("lines") or []]
        lines = [((catalog.get(k) or {}).get("name") or "", q, pr) for k, q, pr in refs]
        priced = [(l[1], l[2]) for l in lines]
    rate = num(d.get("rate"), 1) or 1
    if d["type"] == "cpay":
        total, lines = r2(num(d.get("amount")) * rate), []
    else:
        vat = num(d.get("vatRate"), num(store.settings().get("vat"), 12))
        total = 0.0
        for q, pr in priced:
            base = r2(q * pr)
            total += r2(base + r2(base * vat / 100)) if d.get("vatMode") == "excl" else base
        total = r2(total * rate)
    key = lambda name, q, pr: (name, round(q, 3), round(pr, 2))  # noqa: E731
    sent = sorted(key(str(x.get("name") or ""), num(x.get("qty")), num(x.get("price"))) for x in body.get("items") or [] if isinstance(x, dict))
    if sent != sorted(key(*l) for l in lines) or abs(num(body.get("total")) - total) > 1:
        return 400, {"error": "Чек не совпадает с сохранённым документом — сохраните документ и повторите"}
    vat_rate = num(d.get("vatRate"), num(store.settings().get("vat"), 12))
    mode = d.get("vatMode") or "incl"
    vat_sum = 0.0
    for q, pr in priced:
        base = r2(q * pr)
        vat_sum += r2(base * vat_rate / (100 + vat_rate)) if mode == "incl" else r2(base * vat_rate / 100) if mode == "excl" else 0
    out_items = []
    for ref, q, pr in refs:
        o = catalog.get(ref) or {}
        out_items.append({"name": o.get("name") or "", "qty": q, "price": pr, "sum": r2(q * pr), "vatPercent": vat_rate,
                          "unit": "усл" if d["type"] == "service" else (o.get("unit") or "шт"), "mxik": o.get("mxik") or "", "pkg": o.get("pkg") or "",
                          **({} if d["type"] == "service" else {"barcode": next(iter(re.split(r"[,;\s]+", str(o.get("barcode") or "").strip())), "")})})
    if d["type"] == "cpay":
        out_items = []
    with store.lock:
        who = store._get("customers", str(d.get("customerId") or "")) or {}
        cashier = store._get("employees", str(d.get("authorId") or "")) or {}
    return 200, {"docId": d["id"], "number": d.get("number"), "date": d.get("date"), "type": d["type"],
                 "customer": who.get("name") or "", "customerInn": who.get("inn") or "", "vatPercent": vat_rate, "total": total,
                 "vat": 0 if d["type"] == "cpay" else r2(vat_sum * rate), "payment": "cash" if d.get("pay") == "cash" else "card",
                 "cashier": cashier.get("name") or str(body.get("cashier") or "")[:120], "items": out_items}


def kassa_call(store, me, path, body):
    """Онлайн-касса: сервер пересылает чек в API кассы/оператора (адрес — в настройках, токен — в meta)."""
    perms = store.perms(me["role"])
    st = store.settings()
    cfg = store.meta("kassa", {}) or {}
    if path == "/api/kassa/config":
        if "set:server" not in perms:
            return 403, {"error": "Нет прав"}
        if body.get("token"): cfg["token"] = str(body["token"]).strip()
        if body.get("removeToken"): cfg.pop("token", None)
        store.set_meta("kassa", cfg)
        return 200, {"ok": True}
    if path == "/api/kassa/check" and "set:server" not in perms:
        return 403, {"error": "Нет прав"}
    if st.get("kassaMode") != "http" or not str(st.get("kassaUrl") or "").strip():
        return 400, {"error": "В настройках не задан адрес API кассы"}
    url = str(st["kassaUrl"]).strip()
    if not re.match(r"^https?://", url):
        return 400, {"error": "Адрес кассы должен начинаться с http:// или https://"}
    if path == "/api/kassa/send" and not any(p in perms for p in ("doc:sale", "doc:cpay", "doc:service")):
        return 403, {"error": "Нет прав пробивать чеки"}
    if path == "/api/kassa/send":
        code, body = kassa_check_doc(store, perms, body)
        if code != 200:
            return code, body
    import urllib.request, urllib.error  # noqa: PLC0415,E401
    hdr = {"Content-Type": "application/json", "Accept": "application/json"}
    if cfg.get("token"):
        h = str(st.get("kassaAuthHeader") or "Authorization").strip() or "Authorization"
        tok = cfg["token"]
        hdr[h] = tok if (h.lower() != "authorization" or " " in tok) else "Bearer " + tok
    payload = {"ping": True} if path == "/api/kassa/check" else body
    req = urllib.request.Request(url, data=json.dumps(payload, ensure_ascii=False).encode(), headers=hdr, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            raw = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        txt = e.read().decode("utf-8", "replace")[:300]
        if path == "/api/kassa/check" and e.code < 500:
            return 200, {"ok": True, "note": f"касса ответила {e.code}"}
        return 502, {"error": f"Касса ответила ошибкой {e.code}: {txt}"}
    except Exception as e:  # noqa: BLE001
        return 502, {"error": f"Нет связи с кассой ({url}): {e}"}
    if path == "/api/kassa/check":
        return 200, {"ok": True}
    try:
        j = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        j = {"raw": raw[:300]}
    if isinstance(j, dict) and isinstance(j.get("data"), dict):
        j = {**j, **j["data"]}
    g = lambda *ks: next((str(j[k]) for k in ks if isinstance(j, dict) and j.get(k) not in (None, "")), "")  # noqa: E731
    res = {"ok": True, "fiscalNo": g("fiscalNo", "receiptId", "receipt_id", "receiptSeq", "number"),
           "fiscalSign": g("fiscalSign", "fiscal_sign", "fiscalSignature", "fp"),
           "fiscalDev": g("fiscalDev", "terminalId", "terminal_id", "fiscalModule", "fm"),
           "fiscalUrl": g("fiscalUrl", "qr_url", "qrCodeURL", "qrUrl", "url")}
    log("Касса: чек", body.get("number"), "->", res["fiscalNo"] or "без номера", "от", me["login"])
    return 200, res


DISCOVERY_PORT = 8091


def discovery_loop(port):
    """Отвечает программам-клиентам, которые ищут сервер в локальной сети (широковещательный UDP-запрос)."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("", DISCOVERY_PORT))
    except OSError as e:
        log("Автопоиск сервера недоступен (порт", DISCOVERY_PORT, "занят):", e)
        return
    while True:
        try:
            data, addr = s.recvfrom(512)
            if data.startswith(b"MOBILINE_UCHET?"):
                s.sendto(json.dumps({"app": "mobiline-uchet", "port": port, "host": socket.gethostname()}).encode(), addr)
        except OSError:
            time.sleep(1)


def local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


def main():
    ap = argparse.ArgumentParser(description="Сервер общей базы для Vzaimoraschety.html")
    ap.add_argument("--port", type=int, default=8090)
    ap.add_argument("--db", default=str(HERE / "baza.sqlite"))
    ap.add_argument("--https-port", type=int, default=8443, help="порт HTTPS для телефонов и Face ID (0 — выключить)")
    ap.add_argument("--log", default="", help="файл журнала (при запуске без окна — server.log)")
    a = ap.parse_args()
    if a.log or sys.stdout is None:                  # pythonw / служба: окна нет — пишем в файл
        f = open(a.log or HERE / "server.log", "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = f
    global CHAT_DIR
    CHAT_DIR = Path(a.db).resolve().parent / "chat_files"   # файлы чата — рядом с базой
    pdf_temp_clear()
    store = Store(a.db)
    for fn in (backup_loop, rates_loop, prices_loop, tg_loop, tg_prices_loop, kss_loop):
        threading.Thread(target=fn, args=(store,), daemon=True).start()
    threading.Thread(target=discovery_loop, args=(a.port,), daemon=True).start()
    global CERT_DIR, HTTP_PORT, HTTPS_PORT
    CERT_DIR = Path(a.db).resolve().parent / "certs"
    HTTP_PORT = a.port
    if a.https_port and netsec.HAVE_CRYPTO:
        try:
            import ssl  # noqa: PLC0415
            crt, key = netsec.ensure_certs(CERT_DIR, [store.settings().get("pubHost") or ""])
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.load_cert_chain(crt, key)
            hs = ThreadingHTTPServer(("0.0.0.0", a.https_port), make_handler(store))
            hs.socket = ctx.wrap_socket(hs.socket, server_side=True, do_handshake_on_connect=False)
            threading.Thread(target=hs.serve_forever, daemon=True).start()
            HTTPS_PORT = a.https_port
            netsec.start_mdns(log)
            print(f"  Защищённый адрес (телефоны, Face ID): https://{netsec.MDNS_NAME}:{a.https_port}")
        except Exception as e:  # noqa: BLE001
            log("HTTPS не запущен:", e)
    elif a.https_port:
        log("HTTPS и вход по Face ID недоступны: не установлена библиотека cryptography (pip install cryptography)")
    srv = ThreadingHTTPServer(("0.0.0.0", a.port), make_handler(store))
    print(f"[{datetime.now():%H:%M}] Сервер учёта запущен.")
    print(f"  На этом компьютере:  http://127.0.0.1:{a.port}")
    print(f"  С других компьютеров: http://{local_ip()}:{a.port}")
    print(f"  База: {a.db}")
    print("Не закрывайте это окно, пока работают сотрудники. Остановить: Ctrl+C")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    if sys.argv[1:2] == ["--pdf-job"]:
        pdf_job_child(sys.argv[2], sys.argv[3])
    else:
        main()
