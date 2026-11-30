"""Сетевой режим для Vzaimoraschety.html.

Запуск:  python server.py  [--port 8090] [--db baza.sqlite]
Затем на всех компьютерах сети открыть http://<IP этого компьютера>:8090
Только стандартная библиотека Python 3.
"""
import argparse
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

HERE = Path(__file__).resolve().parent
HTML = HERE / "Vzaimoraschety.html"
COLLS = {"settings", "suppliers", "customers", "items", "services", "warehouses", "employees", "currencies", "docs", "quotes"}
ROLES = {"admin", "manager", "employee"}
# Поля настроек, которые меняет только администратор (реквизиты, печать, подпись)
PROTECTED_SETTINGS = {"company", "inn", "address", "phone", "bank", "account", "mfo", "oked", "director", "accountant",
                      "vat", "currency", "costNoVat", "stamp", "sign", "logo", "kpQr", "kpInit"}
SESSION_TTL = 14 * 24 * 3600
PREFIX = {"receipt": "ПТ", "return": "ВП", "payment": "ОП", "refund": "ВД", "opening": "НП", "service": "ЗН", "sale": "РН",
          "creturn": "ВК", "cpay": "ПП", "copening": "НД", "defect": "АБ", "writeoff": "РТ", "transfer": "ПМ", "stockopen": "ОТ"}


class Store:
    def __init__(self, path):
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS obj (coll TEXT, id TEXT, json TEXT, rev INTEGER, deleted INTEGER DEFAULT 0, PRIMARY KEY (coll, id));
            CREATE INDEX IF NOT EXISTS obj_rev ON obj(rev);
            CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
            CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY, login TEXT UNIQUE COLLATE NOCASE, name TEXT, role TEXT,
                emp_id TEXT, salt TEXT, hash TEXT, active INTEGER DEFAULT 1, created REAL);
            CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, user_id TEXT, expires REAL);
        """)
        self.db.commit()

    def rev(self):
        row = self.db.execute("SELECT MAX(rev) FROM obj").fetchone()
        return row[0] or 0

    def all(self):
        with self.lock:
            data = {c: [] for c in COLLS}
            for coll, js in self.db.execute("SELECT coll, json FROM obj WHERE deleted=0"):
                data.setdefault(coll, []).append(json.loads(js))
            return {"rev": self.rev(), "data": data}

    def changes(self, since):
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

    def allowed_put(self, role, coll, obj):
        """Права на запись: администратор — всё; менеджер — всё, кроме реквизитов/печати в настройках;
        сотрудник — только заказ-наряды, покупатели и коммерческие предложения."""
        if role == "admin":
            return obj
        if coll == "settings":
            if role != "manager":
                return None
            old = self._get("settings", "main") or {}
            merged = dict(obj)
            for k in PROTECTED_SETTINGS:
                if k in old: merged[k] = old[k]
                else: merged.pop(k, None)
            return merged
        if role == "manager":
            return obj
        if coll in ("customers", "quotes"):
            return obj
        if coll == "docs":
            old = self._get("docs", str(obj.get("id")))
            if obj.get("type") == "service" and (old is None or old.get("type") == "service"):
                return obj
        return None

    def sync(self, puts, dels, role="admin"):
        fixes, rejected = [], []
        with self.lock:
            rev = self.rev()
            for p in puts:
                coll, obj = p.get("coll"), p.get("obj") or {}
                oid = str(obj.get("id") or "")
                if coll not in COLLS or not oid:
                    continue
                obj = self.allowed_put(role, coll, obj)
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
                    if role == "employee" or (role == "manager" and d.get("coll") == "settings"):
                        rejected.append({"coll": d.get("coll"), "id": d.get("id")})
                        continue
                    rev += 1
                    self.db.execute("UPDATE obj SET deleted=1, rev=? WHERE coll=? AND id=?", (rev, d["coll"], str(d.get("id"))))
            self.db.commit()
            return {"rev": rev, "fixes": fixes, "rejected": rejected}

    # ---------- пользователи и сессии ----------
    @staticmethod
    def hash_pw(pw, salt):
        return hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), bytes.fromhex(salt), 200_000).hex()

    def has_users(self):
        return self.db.execute("SELECT COUNT(*) FROM users").fetchone()[0] > 0

    def _user_row(self, r):
        return {"id": r[0], "login": r[1], "name": r[2], "role": r[3], "empId": r[4] or "", "active": bool(r[5])}

    def users(self):
        with self.lock:
            return [self._user_row(r) for r in self.db.execute("SELECT id, login, name, role, emp_id, active FROM users ORDER BY login")]

    def save_user(self, u, me_id=None):
        login = str(u.get("login") or "").strip()
        role = u.get("role")
        if not re.fullmatch(r"[\w.\-@]{2,40}", login):
            return "Логин: 2–40 символов (буквы, цифры, точка, дефис)"
        if role not in ROLES:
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


FAILS = {}


def make_handler(store):
    class H(BaseHTTPRequestHandler):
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

        def body(self):
            length = int(self.headers.get("Content-Length") or 0)
            if length > 50_000_000: return None
            try:
                return json.loads(self.rfile.read(length) or b"{}")
            except json.JSONDecodeError:
                return None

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
            me = self.user()
            if u.path == "/api/me":
                return self.send(200, {"user": me}) if me else self.send(401, {"setup": not store.has_users()})
            if not me:
                return self.send(401, {"error": "auth"})
            if u.path == "/api/users":
                return self.send(200, store.users()) if me["role"] == "admin" else self.send(403, {"error": "Нет прав"})
            if u.path == "/api/all":
                return self.send(200, store.all())
            if u.path == "/api/changes":
                since = int((parse_qs(u.query).get("since") or ["0"])[0] or 0)
                return self.send(200, store.changes(since))
            self.send(404, {"error": "not found"})

        def do_POST(self):
            path = urlparse(self.path).path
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
                return self.send(200, {"user": store.session_user(tok := store.new_session(uid))}, cookie=tok)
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
                return self.send(200, {"user": store.session_user(tok)}, cookie=tok)
            if path == "/api/logout":
                store.end_session(self.token())
                return self.send(200, {"ok": True}, cookie="")
            me = self.user()
            if not me:
                return self.send(401, {"error": "auth"})
            if path == "/api/sync":
                return self.send(200, store.sync(body.get("puts") or [], body.get("dels") or [], me["role"]))
            if path == "/api/password":
                err = store.set_password(me["id"], body.get("old"), body.get("new"))
                return self.send(400 if err else 200, {"error": err} if err else {"ok": True})
            if path in ("/api/users", "/api/users/delete"):
                if me["role"] != "admin":
                    return self.send(403, {"error": "Нет прав"})
                err = store.save_user(body, me["id"]) if path == "/api/users" else store.delete_user(body.get("id"), me["id"])
                return self.send(400 if err else 200, {"error": err} if err else {"ok": True})
            self.send(404, {"error": "not found"})

    return H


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
    a = ap.parse_args()
    store = Store(a.db)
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
