"""Сетевой режим для Vzaimoraschety.html.

Запуск:  python server.py  [--port 8090] [--db baza.sqlite]
Затем на всех компьютерах сети открыть http://<IP этого компьютера>:8090
Только стандартная библиотека Python 3.
"""
import argparse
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

    def sync(self, puts, dels):
        fixes = []
        with self.lock:
            rev = self.rev()
            for p in puts:
                coll, obj = p.get("coll"), p.get("obj") or {}
                oid = str(obj.get("id") or "")
                if coll not in COLLS or not oid:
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
                    rev += 1
                    self.db.execute("UPDATE obj SET deleted=1, rev=? WHERE coll=? AND id=?", (rev, d["coll"], str(d.get("id"))))
            self.db.commit()
            return {"rev": rev, "fixes": fixes}


def make_handler(store):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, code, body, ctype="application/json; charset=utf-8"):
            if isinstance(body, (dict, list)):
                body = json.dumps(body, ensure_ascii=False)
            if isinstance(body, str):
                body = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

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
                return self.send(200, {"ok": True})
            if u.path == "/api/all":
                return self.send(200, store.all())
            if u.path == "/api/changes":
                since = int((parse_qs(u.query).get("since") or ["0"])[0] or 0)
                return self.send(200, store.changes(since))
            self.send(404, {"error": "not found"})

        def do_POST(self):
            if urlparse(self.path).path != "/api/sync":
                return self.send(404, {"error": "not found"})
            length = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except json.JSONDecodeError:
                return self.send(400, {"error": "bad json"})
            self.send(200, store.sync(body.get("puts") or [], body.get("dels") or []))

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
