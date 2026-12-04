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
import sys
import urllib.request
import hashlib
import hmac
import secrets
import time
import json
import re
import socket
import sqlite3
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import netsec  # noqa: E402  (HTTPS, имя uchet.local, вход по Face ID)

HERE = Path(__file__).resolve().parent
HTML = HERE / "Vzaimoraschety.html"
CHAT_DIR = HERE / "chat_files"          # файлы из внутреннего чата
CHAT_MAX = 50_000_000
CERT_DIR = HERE / "certs"                # сертификаты HTTPS (создаются сами)
HTTP_PORT, HTTPS_PORT = 8090, 0
STATIC = {"/manifest.webmanifest": "application/manifest+json", "/sw.js": "application/javascript; charset=utf-8",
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
COLLS = {"settings", "suppliers", "customers", "items", "services", "warehouses", "employees", "currencies", "docs", "quotes", "contracts"}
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
    "set:server": {"backupDir", "backupEvery", "backupKeep", "priceDir", "rateAuto", "rateSrc", "lockMin", "kassaUrl", "kassaAuthHeader", "kassaHasToken", "pubHost"},
    "set:prices": {"catRate", "catMarkup", "kpPrices", "kpValid", "kpWarranty", "kpDelivery", "kpPay"},
}
FIELD_PERM = {f: p for p, fs in SET_FIELDS.items() for f in fs}
SESSION_TTL = 14 * 24 * 3600
PREFIX = {"receipt": "ПТ", "return": "ВП", "payment": "ОП", "refund": "ВД", "opening": "НП", "service": "ЗН", "sale": "РН",
          "creturn": "ВК", "cpay": "ПП", "copening": "НД", "defect": "АБ", "writeoff": "РТ", "transfer": "ПМ", "stockopen": "ОТ"}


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
        if coll == "quotes":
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
        if coll == "quotes":
            return "kp:del" in P
        if coll in REF_COLLS:
            return "delref" in P
        return False

    def sync(self, puts, dels, role="admin"):
        fixes, rejected = [], []
        perms = self.perms(role) if role != "admin" else None
        with self.lock:
            rev = self.rev()
            for p in puts:
                coll, obj = p.get("coll"), p.get("obj") or {}
                oid = str(obj.get("id") or "")
                if coll not in COLLS or not oid:
                    continue
                obj = self.allowed_put(role, coll, obj, perms)
                if obj is None:
                    rejected.append({"coll": coll, "id": oid})
                    continue
                if coll == "docs":
                    exists = self.db.execute("SELECT 1 FROM obj WHERE coll='docs' AND id=? AND deleted=0", (oid,)).fetchone()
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
                    rev += 1
                    self.db.execute("UPDATE obj SET deleted=1, rev=? WHERE coll=? AND id=?", (rev, d["coll"], str(d.get("id"))))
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

    def save_user(self, u, me_id=None):
        login = str(u.get("login") or "").strip()
        role = u.get("role")
        if not re.fullmatch(r"[\w.\-@]{2,40}", login):
            return "Логин: 2–40 символов (буквы, цифры, точка, дефис)"
        if role not in self.roles():
            return "Неизвестная роль"
        pw = u.get("password") or ""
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
                    if len(pw) < 6: return "Пароль — не короче 6 символов"
                    salt = secrets.token_hex(16)
                    self.db.execute("UPDATE users SET salt=?, hash=? WHERE id=?", (salt, self.hash_pw(pw, salt), uid))
                if not active or pw:
                    self.db.execute("DELETE FROM sessions WHERE user_id=?" + (" AND user_id<>?" if uid == me_id else ""),
                                    (uid, me_id) if uid == me_id else (uid,))
            else:
                if len(pw) < 6:
                    return "Пароль — не короче 6 символов"
                uid = secrets.token_hex(8); salt = secrets.token_hex(16)
                self.db.execute("INSERT INTO users (id, login, name, role, emp_id, salt, hash, active, created) VALUES (?,?,?,?,?,?,?,1,?)",
                                (uid, login, u.get("name") or login, role, u.get("empId") or "", salt, self.hash_pw(pw, salt), time.time()))
            self.db.commit()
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

    def set_password(self, uid, old, new):
        with self.lock:
            r = self.db.execute("SELECT salt, hash FROM users WHERE id=?", (uid,)).fetchone()
        if not r or not hmac.compare_digest(self.hash_pw(old or "", r[0]), r[1]): return "Старый пароль неверен"
        if len(new or "") < 6: return "Новый пароль — не короче 6 символов"
        salt = secrets.token_hex(16)
        with self.lock:
            self.db.execute("UPDATE users SET salt=?, hash=? WHERE id=?", (salt, self.hash_pw(new, salt), uid)); self.db.commit()
        return None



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


def rebuild_catalog(store, force=False):
    """Пересобирает katalog.js, если в папке прайсов появились или изменились файлы Excel."""
    st = store.settings()
    if not str(st.get("priceDir") or "").strip():
        return "Папка прайсов не указана"
    try:
        d = resolve_dir(st["priceDir"])
        files = sorted(f for f in d.glob("*.xls*") if not f.name.startswith("~$"))
        if not files:
            raise FileNotFoundError(f"в папке {d} нет файлов Excel")
        sig = ";".join(f"{f.name}:{f.stat().st_mtime:.0f}:{f.stat().st_size}" for f in files)
        info = store.meta("catalog", {}) or {}
        if not force and info.get("sig") == sig and info.get("ok"):
            return None
        sys.path.insert(0, str(HERE))
        import katalog_build  # noqa: PLC0415 — нужен только для пересборки (openpyxl, pillow)
        katalog_build.build([str(f) for f in files], str(HERE / "katalog.js"))
        store.set_meta("catalog", {"ok": True, "sig": sig, "at": datetime.now().isoformat(timespec="seconds"),
                                   "files": [f.name for f in files], "ver": int(time.time())})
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
            if str(store.settings().get("priceDir") or "").strip():
                rebuild_catalog(store)
        except Exception as e:  # noqa: BLE001
            log("prices_loop:", e)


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


def ai_call(store, user, body):
    """Один шаг диалога: браузер присылает историю и описание инструментов, сервер добавляет ключ и вызывает Claude.
    Инструменты (поиск по базе, создание документов) выполняет программа в браузере с правами пользователя."""
    st = ai_status(store)
    if not st["sdk"]:
        return 503, {"error": "На сервере не установлена библиотека anthropic. Выполните: pip install anthropic"}
    if not st["hasKey"]:
        return 503, {"error": "Не задан ключ Claude API. Администратор вводит его в Настройках → Чат-помощник."}
    if not st["enabled"]:
        return 503, {"error": "Помощник отключён администратором."}
    now = time.time()
    calls = [t for t in AI_CALLS.get(user["id"], []) if now - t < 60]
    if len(calls) >= 30:
        return 429, {"error": "Слишком много запросов к помощнику. Подождите минуту."}
    AI_CALLS[user["id"]] = calls + [now]
    messages, tools, system = body.get("messages"), body.get("tools") or [], str(body.get("system") or "")
    if not isinstance(messages, list) or not messages:
        return 400, {"error": "Пустой запрос"}
    import anthropic  # noqa: PLC0415
    cfg = store.meta("ai", {}) or {}
    client = anthropic.Anthropic(api_key=cfg.get("key")) if cfg.get("key") else anthropic.Anthropic()
    try:
        resp = client.beta.messages.create(
            model=st["model"],
            max_tokens=16000,
            system=system,
            tools=tools,
            messages=messages,
            output_config={"effort": "medium"},
            cache_control={"type": "ephemeral"},          # кэш неизменной части (инструкции и инструменты)
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",                          # при отказе модели запрос продолжит запасная модель
        )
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


FAILS = {}


def make_handler(store):
    class H(BaseHTTPRequestHandler):
        server_version = "MobilineUchet"
        sys_version = ""
        def log_message(self, *a):
            pass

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
                self.send_header("Set-Cookie", f"sid={cookie}; Path=/; HttpOnly; SameSite=Strict" + ("; Max-Age=0" if cookie == "" else f"; Max-Age={SESSION_TTL}"))
            self.end_headers()
            self.wfile.write(body)

        def token(self):
            for part in (self.headers.get("Cookie") or "").split(";"):
                k, _, v = part.strip().partition("=")
                if k == "sid": return v
            return ""

        def user(self):
            return store.session_user(self.token())

        def origin_ok(self, origin):
            """Подпись Face ID принимаем только для того адреса, по которому пришёл запрос (https://имя:порт)."""
            host = (self.headers.get("Host") or "").lower()
            return bool(host) and origin.lower() == "https://" + host

        def me_payload(self, me):
            return {"user": me, "roles": store.roles()}

        def body(self):
            length = int(self.headers.get("Content-Length") or 0)
            if length > 50_000_000: return None
            try:
                return json.loads(self.rfile.read(length) or b"{}")
            except json.JSONDecodeError:
                return None

        def chat_upload(self):
            me = self.user()
            if not me:
                return self.send(401, {"error": "auth"})
            from urllib.parse import unquote
            room = unquote(self.headers.get("X-Room") or "")
            name = os.path.basename(unquote(self.headers.get("X-File-Name") or "file")).strip()[:200] or "file"
            ftype = (self.headers.get("Content-Type") or "application/octet-stream").split(";")[0].strip()[:100]
            length = int(self.headers.get("Content-Length") or 0)
            if not store.chat_room_ok(room, me["id"]):
                return self.send(403, {"error": "Нет доступа"})
            if not 0 < length <= CHAT_MAX:
                return self.send(400, {"error": f"Файл пустой или больше {CHAT_MAX // 1_000_000} МБ"})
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
                return self.send(400, {"error": "Нужен файл Excel (.xlsx)"})
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 < length <= 80_000_000:
                return self.send(400, {"error": "Файл пустой или больше 80 МБ"})
            data = self.rfile.read(length)
            st = store.settings()
            if not str(st.get("priceDir") or "").strip():   # иначе каталог пересоберётся из одного этого файла
                return self.send(400, {"error": "Сначала в Настройках → «Каталог из прайсов» укажите папку, где лежат ВСЕ прайс-листы: каталог собирается из всех файлов этой папки."})
            d = resolve_dir(st["priceDir"])
            d.mkdir(parents=True, exist_ok=True)
            try:                                          # прежний прайс того же поставщика убираем в архив
                sys.path.insert(0, str(HERE)); import katalog_build  # noqa: PLC0415
                src = katalog_build.source_name(name)
                arch = d / "Архив"
                for old in d.glob("*.xls*"):
                    if old.name != name and katalog_build.source_name(old.name) == src:
                        arch.mkdir(exist_ok=True); old.replace(arch / f"{datetime.now():%Y-%m-%d}_{old.name}")
            except Exception as e:  # noqa: BLE001
                log("Архив прайсов:", e)
            (d / name).write_bytes(data)
            threading.Thread(target=rebuild_catalog, args=(store, True), daemon=True).start()
            log("Загружен прайс:", name, "от", me["login"])
            return self.send(200, {"ok": True, "file": name, "dir": str(d)})

        def do_GET(self):
            u = urlparse(self.path)
            if u.path in ("/", "/index.html", "/Vzaimoraschety.html"):
                return self.send(200, HTML.read_bytes(), "text/html; charset=utf-8")
            if u.path == "/katalog.js":
                f = HTML.parent / "katalog.js"
                if f.exists():
                    return self.send(200, f.read_bytes(), "application/javascript; charset=utf-8")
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
            if u.path == "/api/roles":
                return self.send(200, {"roles": store.roles()})
            if not me:
                return self.send(401, {"error": "auth"})
            if u.path == "/api/users":
                return self.send(200, store.users()) if me["role"] == "admin" else self.send(403, {"error": "Нет прав"})
            if u.path == "/api/all":
                return self.send(200, store.all())
            if u.path == "/api/changes":
                q = parse_qs(u.query)
                since = int((q.get("since") or ["0"])[0] or 0)
                wait = min(25.0, num((q.get("wait") or ["0"])[0]))
                res = store.changes(since, wait)
                if wait and not self.user():              # пока ждали, пользователя отключили или сменили пароль
                    return self.send(401, {"error": "auth"})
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
            if u.path.startswith("/api/chat/file/"):
                fid = u.path.rsplit("/", 1)[1]
                r = store.chat_file(fid) if re.fullmatch(r"[0-9a-f]{32}", fid) else None
                if not r or not store.chat_room_ok(r[0], me["id"]) or not (CHAT_DIR / fid).exists():
                    return self.send(404, {"error": "Файл не найден"})
                from urllib.parse import quote
                data = (CHAT_DIR / fid).read_bytes()
                inline = (r[2] or "").startswith("image/") and "dl" not in parse_qs(u.query)
                self.send_response(200)
                self.send_header("Content-Type", (r[2] if inline else "application/octet-stream") or "application/octet-stream")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Content-Disposition", f"{'inline' if inline else 'attachment'}; filename*=UTF-8''{quote(r[1] or 'file')}")
                self.send_header("Cache-Control", "private, max-age=86400")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(data)
                return
            if u.path == "/api/ai/status":
                return self.send(200, ai_status(store))
            if u.path == "/api/status":
                if "set:server" not in store.perms(me["role"]):
                    return self.send(403, {"error": "Нет прав"})
                return self.send(200, {"backup": store.meta("backup"), "rates": store.meta("rates"), "catalog": store.meta("catalog"),
                                       "ai": ai_status(store), "here": str(HERE), "db": str(Path(store.path).resolve())})
            self.send(404, {"error": "not found"})

        def do_POST(self):
            path = urlparse(self.path).path
            if path == "/api/prices/upload":                 # файл Excel без JSON-обёртки
                return self.upload_price()
            if path == "/api/chat/file":
                return self.chat_upload()
            body = self.body()
            if body is None:
                return self.send(400, {"error": "bad json"})
            ip = self.client_address[0]
            if path == "/api/setup":                      # первый администратор — только пока нет пользователей
                if store.has_users():
                    return self.send(403, {"error": "Администратор уже создан"})
                err = store.save_user({"login": body.get("login"), "name": body.get("name"), "role": "admin", "password": body.get("password")})
                if err: return self.send(400, {"error": err})
                uid = store.check_login(body.get("login"), body.get("password"))
                tok = store.new_session(uid)
                return self.send(200, self.me_payload(store.session_user(tok)), cookie=tok)
            if path == "/api/login":
                f = FAILS.get(ip, [0, 0])
                if f[1] > time.time():
                    return self.send(429, {"error": f"Слишком много попыток. Подождите {int(f[1] - time.time()) // 60 + 1} мин."})
                uid = store.check_login(body.get("login"), body.get("password"))
                if not uid:
                    f[0] += 1
                    if f[0] >= 8: f[:] = [0, time.time() + 300]
                    FAILS[ip] = f
                    time.sleep(0.7)
                    return self.send(401, {"error": "Неверный логин или пароль"})
                FAILS.pop(ip, None)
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
                f = FAILS.get(ip, [0, 0])
                if f[1] > time.time():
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
                    f[0] += 1
                    if f[0] >= 8: f[:] = [0, time.time() + 300]
                    FAILS[ip] = f
                    return self.send(401, {"error": str(e) or "Вход не выполнен"})
                FAILS.pop(ip, None)
                store.pk_used(k["id"], cnt)
                tok = store.new_session(k["user"])
                log("Вход по Face ID / Windows Hello:", k["login"], "с", ip)
                return self.send(200, self.me_payload(store.session_user(tok)), cookie=tok)
            me = self.user()
            if not me:
                return self.send(401, {"error": "auth"})
            if path == "/api/sync":
                return self.send(200, store.sync(body.get("puts") or [], body.get("dels") or [], me["role"]))
            if path == "/api/ai":
                if "ai:use" not in store.perms(me["role"]):
                    return self.send(403, {"error": "Помощник недоступен для вашей роли"})
                code, res = ai_call(store, me, body)
                return self.send(code, res)
            if path == "/api/roles":
                if me["role"] != "admin":
                    return self.send(403, {"error": "Права меняет только администратор"})
                err = store.save_roles(body.get("roles"))
                return self.send(400 if err else 200, {"error": err} if err else {"ok": True, "roles": store.roles()})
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
                err = store.set_password(me["id"], body.get("old"), body.get("new"))
                return self.send(400 if err else 200, {"error": err} if err else {"ok": True})
            if path in ("/api/users", "/api/users/delete"):
                if me["role"] != "admin":
                    return self.send(403, {"error": "Нет прав"})
                err = store.save_user(body, me["id"]) if path == "/api/users" else store.delete_user(body.get("id"), me["id"])
                store.users_ver = getattr(store, "users_ver", 0) + 1
                store.notify()
                return self.send(400 if err else 200, {"error": err} if err else {"ok": True})
            self.send(404, {"error": "not found"})

    return H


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
    if st.get("kassaMode") != "http" or not str(st.get("kassaUrl") or "").strip():
        return 400, {"error": "В настройках не задан адрес API кассы"}
    url = str(st["kassaUrl"]).strip()
    if not re.match(r"^https?://", url):
        return 400, {"error": "Адрес кассы должен начинаться с http:// или https://"}
    if path == "/api/kassa/send" and not any(p in perms for p in ("doc:sale", "doc:cpay", "doc:service")):
        return 403, {"error": "Нет прав пробивать чеки"}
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
    store = Store(a.db)
    for fn in (backup_loop, rates_loop, prices_loop):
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
    main()
