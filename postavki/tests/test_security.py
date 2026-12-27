"""Проверки защиты: каждый тест повторяет способ обойти права и должен получать отказ.

Сервер поднимается на 127.0.0.1 с временной базой, без интернета и фоновых задач.
"""
import base64
import http.client
import json
import pathlib
import re
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import server  # noqa: E402

ADMIN_PW, USER_PW = "admin-password-1", "worker-password-1"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = pathlib.Path(self.tmp.name)
        server.CHAT_DIR, server.CERT_DIR, server.log = d / "chat", d / "certs", lambda *a: None
        if hasattr(server, "GUARD"):
            server.GUARD.reset()
        server.FAILS.clear() if hasattr(server, "FAILS") else None
        self.store = server.Store(str(d / "test.sqlite"))
        handler = server.make_handler(self.store)
        handler.log_message = lambda *a: None
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_port}/"
        r = self.raw("api/setup", {"login": "admin", "password": ADMIN_PW, "name": "Админ"})
        self.admin = r.headers["Set-Cookie"].split(";")[0]

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def raw(self, path, body=None, cookie="", data=None, headers=None):
        h = {"Content-Type": "application/json", "Cookie": cookie, **(headers or {})}
        if data is None and body is not None:
            data = json.dumps(body).encode()
        return urllib.request.urlopen(urllib.request.Request(self.url + path, data=data, headers=h), timeout=20)

    def api(self, path, body=None, cookie=None):
        """(код, ответ) — без исключений на отказ."""
        try:
            r = self.raw(path, body, self.admin if cookie is None else cookie)
            return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def login(self, login, pw=USER_PW):
        try:
            r = self.raw("api/login", {"login": login, "password": pw})
            return r.status, r.headers["Set-Cookie"].split(";")[0]
        except urllib.error.HTTPError as e:
            return e.code, ""

    def user(self, role, login=None):
        login = login or role
        code, r = self.api("api/users", {"login": login, "role": role, "password": USER_PW})
        self.assertEqual(code, 200, r)
        return self.login(login)[1]

    def uid(self, login):
        return next(u["id"] for u in self.store.users() if u["login"] == login)

    def put(self, coll, obj, cookie=None):
        return self.api("api/sync", {"puts": [{"coll": coll, "obj": obj}], "dels": []}, cookie)[1]

    def data(self, cookie):
        return self.api("api/all", cookie=cookie)[1]["data"]


class Injection(Base):
    def test_markup_in_identifiers_and_fields_is_refused(self):
        worker = self.user("employee")
        bad = [("docs", {"id": '"><img src=x onerror=alert(1)>', "type": "service", "number": "ЗН-1"}),
               ("docs", {"id": "d1", "type": "service", "number": "<img src=x>"}),
               ("docs", {"id": "d2", "type": "service", "date": '"><b>'}),
               ("docs", {"id": "d3", "type": "service", "works": [{"serviceId": "a');alert(1);//", "qty": 1}]}),
               ("docs", {"id": "d4", "type": "service", "works": [{"qty": "<img src=x>"}]})]
        for coll, obj in bad:
            r = self.put(coll, obj, worker)
            self.assertTrue(r.get("rejected"), obj)
        for obj in ({"id": "c1", "number": "1", "file": "javascript:alert(1)"},):
            self.assertTrue(self.put("contracts", obj).get("rejected"), "администратору тоже нельзя")
        self.assertEqual(self.data(self.admin)["docs"], [])

    def test_ordinary_records_are_accepted(self):
        for coll, obj in (("docs", {"id": "lx1abc", "type": "service", "number": "ЗН-00001", "date": "2026-12-26", "status": "done",
                                    "works": [{"serviceId": "s_1", "qty": "1 000,5", "price": 85000, "device": "HP 85A «тест» O'zbek"}]}),
                          ("contracts", {"id": "k1", "number": "45/А", "file": "data:application/pdf;base64,JVBERi0=", "fileExt": ".pdf"}),
                          ("customers", {"id": "c1", "name": 'ООО "Ромашка" <тест>'})):
            self.assertFalse(self.put(coll, obj).get("rejected"), obj)

    def test_estimate_values_with_units_and_inches_are_accepted(self):
        for coll in ("estimates", "quotes"):
            obj = {"id": coll + "1", "number": "1", "rows": [{"type": 'Шкаф 19"', "qty": "10 м", "price": "1 200,50 сум", "img": "data:image/png;base64,AAAA"}]}
            self.assertFalse(self.put(coll, obj).get("rejected"), obj)
        self.assertTrue(self.put("quotes", {"id": "q2", "eq": [{"img": '"><script>'}]}).get("rejected"))
        self.assertTrue(self.put("estimates", {"id": "e2", "acts": [{"n": "<img src=x onerror=alert(1)>"}]}).get("rejected"))
        self.assertTrue(self.put("quotes", {"id": "q3", "plan": {"w": '1"><img src=x>'}}).get("rejected"))
        self.assertFalse(self.put("quotes", {"id": "q4", "plan": {"w": 30, "labels": [{"text": 'Щит 19"'}]}}).get("rejected"))

    def test_price_manager_keeps_own_rate_and_surcharge(self):
        self.store.sync([{"coll": "settings", "obj": {"id": "main", "catRate": 12000}}], [], "admin")
        self.assertEqual(self.api("api/roles", {"roles": {**self.store.roles(), "pricer": {"name": "Ценовик", "perms": ["set:prices"]}}})[0], 200)
        r = self.put("settings", {"id": "main", "catRate": 12000, "catRateOwn": 13100, "catBankPct": 12}, self.user("pricer"))
        self.assertFalse(r.get("rejected"), r)
        st = self.store.settings()
        self.assertEqual((st["catRateOwn"], st["catBankPct"]), (13100, 12))

    def test_drawing_sheets_follow_estimate_rights(self):
        import base64
        jpg = base64.b64encode(b"\xff\xd8\xff\xd9").decode()
        self.assertEqual(self.api("api/roles", {"roles": {**self.store.roles(), "pricer": {"name": "Ценовик", "perms": ["set:prices"]}}})[0], 200)
        worker = self.user("pricer")
        self.assertEqual(self.api("api/planimg", {"est": "e1", "data": jpg})[0], 400, "сметы ещё нет")
        self.put("estimates", {"id": "e1", "number": "1", "date": "2027-01-01", "spec": {}})
        self.assertEqual(self.api("api/planimg", {"est": "e1", "data": jpg}, worker)[0], 403)
        code, res = self.api("api/planimg", {"est": "e1", "data": jpg})[:2]
        self.assertEqual(code, 200, res)
        self.assertEqual(self.api("api/planimg/" + res["id"], None, worker)[0], 403)
        self.assertEqual(self.api("api/planimg", {"est": "e1", "data": base64.b64encode(b"<svg>").decode()})[0], 400)

    def test_project_reading_needs_estimate_rights(self):
        keeper = self.user("storekeeper")
        self.assertEqual(self.api("api/pdfsplit", {"data": ""}, keeper)[0], 403)
        self.assertEqual(self.api("api/pdfexact", {"data": ""}, keeper)[0], 403)
        self.assertEqual(self.api("api/ai", {"messages": [{"role": "user", "content": "x"}], "tools": [{"name": "spec"}]}, keeper)[0], 403)

    def test_every_pdf_route_needs_estimate_rights(self):
        keeper = self.user("storekeeper")
        for path in ("pdftext", "pdfnorms", "pdfpages", "pdfexact", "pdfsplit"):
            self.assertEqual(self.api("api/" + path, {"data": ""}, keeper)[0], 403, path)

    def test_broken_or_endless_pdf_leaves_the_server_working(self):
        junk = base64.b64encode(b"%PDF-1.7 junk").decode()
        for path in ("pdftext", "pdfnorms", "pdfpages", "pdfexact", "pdfsplit"):
            code, res = self.api("api/" + path, {"data": junk})
            self.assertEqual((code, bool(res.get("error"))), (400, True), (path, res))
        saved = server.PDF_PART_SECONDS
        server.PDF_PART_SECONDS = 0.001                             # разбор не уложился в срок
        try:
            code, res = self.api("api/pdftext", {"data": junk})
        finally:
            server.PDF_PART_SECONDS = saved
        self.assertEqual(code, 400)
        self.assertIn("слишком долго", res["error"])
        self.assertEqual(self.api("api/me")[0], 200)

    def test_computer_check_is_for_the_administrator(self):
        self.assertEqual(self.api("api/selfcheck", {}, self.user("manager"))[0], 403)
        code, res = self.api("api/selfcheck", {})
        self.assertEqual(code, 200, res)
        self.assertEqual([c["name"] for c in res["checks"] if not c["ok"] and c["name"] not in ("Память компьютера", "Свободное место на диске с базой")], [], res)
        self.assertNotIn("test.sqlite", str(res))

    def test_pdf_queue_is_short(self):
        junk = {"data": base64.b64encode(b"%PDF-1.7 junk").decode()}
        taken = 0
        while server.PDF_QUEUE.acquire(blocking=False):
            taken += 1
        try:
            self.assertEqual(self.api("api/pdftext", junk)[0], 503)
        finally:
            for _ in range(taken):
                server.PDF_QUEUE.release()
        self.assertEqual(self.api("api/pdftext", junk)[0], 400)

    def test_pdf_reading_has_a_memory_limit(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import server\n"
                "assert server.limit_memory(600_000_000)\n"
                "try:\n    bytearray(900_000_000); print('allocated')\nexcept MemoryError:\n    print('stopped')")
        folder = str(pathlib.Path(server.__file__).parent)
        r = subprocess.run([sys.executable, "-c", code, folder], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.stdout.strip(), "stopped", r.stderr)

    def test_norm_codes_cannot_carry_markup(self):
        bad = '"><img src=x onerror=alert(1)>'
        for st in ({"normUser": {bad: ["n", "u", []]}}, {"normUser": {"1": ["n", "u", [[bad, 1]]]}},
                   {"resUser": {bad: ["n", "u", "T"]}}, {"resPrices": {bad: 1}}):
            res = self.api("api/sync", {"puts": [{"coll": "settings", "obj": {"id": "main", **st}}], "dels": []})[1]
            self.assertIn("недопустимые символы", str(res.get("rejected")), st)
        ok = {"id": "main", "normUser": {"Ц1009-1-2": ['Шкаф 19"', "шт", [["С101", 1]]]}}
        self.assertFalse(self.api("api/sync", {"puts": [{"coll": "settings", "obj": ok}], "dels": []})[1].get("rejected"))

    def test_svg_is_never_opened_inline(self):
        worker = self.user("employee")
        out = {}
        for name, ftype, body in (("a.svg", "image/svg+xml", SVG), ("a.png", "image/png", SVG), ("b.png", "image/png", PNG)):
            r = json.load(self.raw("api/chat/file", None, worker, data=body,
                                   headers={"X-Room": "all", "X-File-Name": name, "Content-Type": ftype}))
            msg = next(m for m in self.api("api/chat/list")[1]["msgs"] if m["id"] == r["id"])
            g = self.raw("api/chat/file/" + msg["file"]["id"], cookie=self.admin)
            out[(name, body)] = (g.headers["Content-Disposition"].split(";")[0], g.headers["Content-Type"],
                                 g.headers.get("Content-Security-Policy", ""))
        self.assertEqual(out[("a.svg", SVG)][0], "attachment")
        self.assertEqual(out[("a.png", SVG)][0], "attachment", "тип от отправителя не должен решать")
        self.assertEqual(out[("b.png", PNG)][:2], ("inline", "image/png"))
        self.assertTrue(all("sandbox" in v[2] for v in out.values()))


class Reading(Base):
    def fill(self):
        self.put("suppliers", {"id": "sp1", "name": "Поставщик", "account": "SECRET-ACC", "phone": "+998"})
        self.put("customers", {"id": "c1", "name": "Клиент", "phone": "CLIENT-PHONE"})
        self.put("contracts", {"id": "k1", "number": "1", "customerId": "c1", "file": "data:application/pdf;base64,U0VDUkVU"})
        self.put("docs", {"id": "r1", "type": "receipt", "number": "ПТ-1", "supplierId": "sp1", "lines": [{"itemId": "i1", "qty": 5, "price": 777001}]})
        self.put("docs", {"id": "s1", "type": "sale", "number": "РН-1", "customerId": "c1", "lines": [{"itemId": "i1", "qty": 2, "price": 888002}]})
        self.put("docs", {"id": "p1", "type": "cpay", "number": "ПП-1", "customerId": "c1", "amount": 999003})
        self.put("quotes", {"id": "q1", "number": "КП-1", "eq": []})
        self.put("settings", {"id": "main", "company": "ООО", "backupDir": "D:\\SECRET-DIR", "kassaUrl": "https://kassa.example/SECRET"})

    def test_storekeeper_sees_quantities_but_not_sales_money(self):
        self.fill()
        keeper = self.user("storekeeper")
        for d in (self.data(keeper), {"docs": [p["obj"] for p in self.api("api/changes?since=0", cookie=keeper)[1]["puts"] if p["coll"] == "docs"]}):
            docs = {x["id"]: x for x in d["docs"]}
            self.assertEqual(docs["r1"]["lines"][0]["price"], 777001, "свои приходы — полностью")
            self.assertEqual(docs["s1"]["lines"][0]["qty"], 2)
            self.assertNotIn("888002", json.dumps(docs))
            self.assertNotIn("p1", docs)
        text = json.dumps(self.data(keeper), ensure_ascii=False)
        for secret in ("CLIENT-PHONE", "999003", "SECRET-DIR", "kassa.example", "КП-1"):
            self.assertNotIn(secret, text)

    def test_employee_sees_no_suppliers_or_contract_scans(self):
        self.fill()
        worker = self.user("employee")
        text = json.dumps(self.data(worker), ensure_ascii=False)
        for secret in ("SECRET-ACC", "U0VDUkVU", "777001", "888002", "999003"):
            self.assertNotIn(secret, text)
        self.assertIn("CLIENT-PHONE", text)

    def test_full_roles_and_backup_see_everything(self):
        self.fill()
        for who in (self.admin, self.user("manager")):
            text = json.dumps(self.data(who), ensure_ascii=False)
            for v in ("SECRET-ACC", "U0VDUkVU", "777001", "888002", "999003"):
                self.assertIn(v, text)
        self.assertIn("999003", json.dumps(self.store.export()), "копия базы — полная")

    def test_hidden_settings_survive_save_by_restricted_role(self):
        self.fill()
        self.assertEqual(self.api("api/roles", {"roles": {**self.store.roles(), "pricer": {"name": "Ценовик", "perms": ["set:prices"]}}})[0], 200)
        boss = self.user("pricer")
        st = next(x for x in self.data(boss)["settings"] if x["id"] == "main")
        self.assertNotIn("backupDir", st)
        r = self.put("settings", {**st, "kpValid": 30}, boss)
        self.assertFalse(r.get("rejected"), r)
        full = self.store.settings()
        self.assertEqual((full["kpValid"], full["backupDir"], full["company"]), (30, "D:\\SECRET-DIR", "ООО"))

    def test_bot_answers_follow_view_rights(self):
        self.fill()
        P = self.store.perms("employee")
        self.assertEqual({r["doc"].split()[-1] for r in server.bot_docs(self.store, types=server.doc_scope(P))} & {"ПТ-1", "РН-1", "ПП-1"}, set())
        self.assertNotIn("stock", [t["name"] for t in server.tg_tools_for(P)])

    def test_prices_catalog_and_roles_need_login(self):
        for path in ("katalog.js", "api/roles", "api/tg/groups"):
            self.assertIn(self.api(path, cookie="")[0], (401, 403), path)
        self.assertIn(self.api("api/tg/groups", cookie=self.user("employee"))[0], (403,))


class Accounts(Base):
    def test_guard_limits_one_login_from_many_addresses(self):
        g = server.Guard()
        waits = [g.take(("ip", f"10.0.0.{i}"), ("login", "admin")) for i in range(14)]
        self.assertTrue(waits[-1] > 0 and waits[0] == 0)

    def test_ai_list_matches_the_program(self):
        html = (HERE.parent / "Vzaimoraschety.html").read_text("utf-8")
        # описания инструментов чата: {name, desc, …}; кавычки зависят от того, исходный это файл или собранный
        names = set(re.findall(r"""\bname:\s*['"]([a-z_]+)['"],\s*desc""", html))
        self.assertGreater(len(names), 10)
        self.assertEqual(names - server.AI_TOOL_NAMES, set())

    def test_password_change_drops_other_sessions_only(self):
        first = self.user("employee")
        second = self.login("employee")[1]
        self.assertEqual(self.api("api/password", {"old": USER_PW, "new": "another-password-2"}, second)[0], 200)
        self.assertEqual(self.api("api/me", cookie=first)[0], 401)
        self.assertEqual(self.api("api/me", cookie=second)[0], 200)

    def test_admin_reset_removes_passkeys_and_telegram(self):
        worker = self.user("employee")
        uid = self.uid("employee")
        self.store.pk_add(uid, {"id": "key1", "rp": "x"}, "чужой телефон")
        self.store.set_meta("tg_links", {"42": {"uid": uid}})
        self.api("api/users", {"id": uid, "login": "employee", "role": "employee", "password": "reset-password-3"})
        self.assertEqual(self.store.pk_list(uid), [])
        self.assertEqual(self.store.meta("tg_links"), {})
        self.assertEqual(self.api("api/me", cookie=worker)[0], 401)

    def test_short_password_changes_nothing(self):
        self.user("employee")
        uid = self.uid("employee")
        code, _ = self.api("api/users", {"id": uid, "login": "renamed", "role": "manager", "password": "123"})
        self.assertEqual(code, 400)
        self.assertEqual([(u["login"], u["role"]) for u in self.store.users() if u["id"] == uid], [("employee", "employee")])

    def test_old_session_cannot_add_passkey_or_telegram(self):
        worker = self.user("employee")
        with self.store.lock:
            self.store.db.execute("UPDATE sessions SET expires = expires - 3600")
            self.store.db.commit()
        self.assertEqual(self.api("api/passkey/reg/begin", {}, worker)[0], 403)
        self.assertEqual(self.api("api/tg/link", {}, worker)[0], 403)

    def test_password_guessing_is_limited_even_with_own_logins_between(self):
        self.user("employee", "thief")
        codes = []
        for i in range(30):
            codes.append(self.login("admin", f"guess-number-{i}")[0])
            if i % 5 == 4:
                self.login("thief")
        self.assertIn(429, codes)
        self.assertLessEqual(codes.count(401), 12)


class Outside(Base):
    def groups(self, **g):
        self.store.set_meta("tg_groups", g)

    def test_new_telegram_group_waits_for_admin(self):
        server.tg_group_add(self.store, {"id": -100, "title": "Чужая группа", "type": "group"})
        self.assertIs(server.tg_groups(self.store)["-100"].get("approved"), False)
        self.store.set_meta("tg", {"token": "123456:" + "a" * 35})
        code, r = self.api("api/tg/send", {"chat": "-100", "text": "долг", "kind": "text"})
        self.assertEqual(code, 403, r)
        self.assertEqual(self.api("api/tg/groups/approve", {"chat": "-100"}, self.user("employee"))[0], 403)
        self.assertEqual(self.api("api/tg/groups/approve", {"chat": "-100"})[0], 200)
        self.assertIs(server.tg_groups(self.store)["-100"]["approved"], True)

    def test_storekeeper_cannot_bind_group_to_customer(self):
        self.groups(**{"-1": {"title": "Г", "type": "group"}})
        keeper = self.user("storekeeper")
        party = {"coll": "customers", "id": "c1", "name": "Клиент"}
        self.assertEqual(self.api("api/tg/assign", {"chat": "-1", "party": party}, keeper)[0], 403)
        self.assertEqual(self.api("api/tg/assign", {"chat": "-1", "party": {"coll": "suppliers", "id": "s1"}}, keeper)[0], 200)
        self.assertEqual(self.api("api/tg/assign", {"chat": "-1", "party": party})[0], 200)
        self.assertEqual(self.api("api/tg/assign", {"chat": "-1", "party": None}, keeper)[0], 403)

    def test_receipt_must_match_the_document(self):
        worker = self.user("employee")
        self.put("services", {"id": "s1", "name": "Монтаж"})
        self.put("docs", {"id": "d1", "type": "service", "number": "ЗН-1", "vatMode": "incl", "vatRate": 12,
                          "works": [{"serviceId": "s1", "qty": 2, "price": 100}]})
        self.put("settings", {"id": "main", "kassaMode": "http", "kassaUrl": "http://127.0.0.1:9/secret-path"})
        good = {"docId": "d1", "number": "ЗН-1", "total": 200, "items": [{"name": "Монтаж", "qty": 2, "price": 100}]}
        code, sent = server.kassa_check_doc(self.store, self.store.perms("employee"), {**good, "vat": 0, "payment": "cash", "customer": "Кто угодно",
                                                                                     "items": [{**good["items"][0], "mxik": "999", "sum": 1}]})
        self.assertEqual(code, 200)
        self.assertEqual((sent["vat"], sent["payment"], sent["customer"], sent["items"][0]["sum"], sent["items"][0]["mxik"]), (21.43, "card", "", 200, ""))
        for bad in ({**good, "docId": "нет"}, {**good, "total": 999999},
                    {**good, "items": [{"name": "Монтаж", "qty": 2, "price": 999}]},
                    {**good, "items": good["items"] + [{"name": "Лишнее", "qty": 1, "price": 1}]}):
            self.assertNotEqual(self.api("api/kassa/send", bad, worker)[0], 200, bad)
            self.assertNotEqual(server.kassa_check_doc(self.store, self.store.perms("employee"), bad)[0], 200, bad)
        code, r = self.api("api/kassa/check", {}, worker)
        self.assertEqual(code, 403, r)

    def test_ai_accepts_only_the_program_tools(self):
        ok = {"messages": [{"role": "user", "content": "x"}], "system": "s", "tools": [{"name": "stock"}]}
        self.assertIsNone(server.ai_request_error(ok))
        for bad in ({**ok, "tools": [{"type": "web_search_20250305", "name": "web_search"}]},
                    {**ok, "tools": [{"name": "shell", "description": "", "input_schema": {}}]},
                    {**ok, "system": "x" * 400_000}):
            self.assertIsNotNone(server.ai_request_error(bad))

    def test_broken_length_and_anonymous_bodies_are_refused(self):
        for path, length in (("/api/sync", "-1"), ("/api/sync", "40000000"), ("/api/login", "40000000")):
            c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=5)
            c.putrequest("POST", path)
            c.putheader("Content-Length", length)
            c.endheaders()
            self.assertIn(c.getresponse().status, (400, 401), (path, length))
            c.close()

    def test_first_admin_only_from_the_server_computer(self):
        self.assertTrue(server.is_this_computer("127.0.0.1"))
        self.assertFalse(server.is_this_computer("203.0.113.7"))


class Certificates(unittest.TestCase):
    def test_new_authority_is_limited_to_local_names(self):
        if not server.netsec.HAVE_CRYPTO:
            self.skipTest("нет cryptography")
        from cryptography import x509
        with tempfile.TemporaryDirectory() as d:
            server.netsec.ensure_certs(d)
            ca = x509.load_pem_x509_certificate((pathlib.Path(d) / "ca.crt").read_bytes())
            nc = ca.extensions.get_extension_for_class(x509.NameConstraints).value
            names = [n.value for n in nc.permitted_subtrees if isinstance(n, x509.DNSName)]
            self.assertIn("local", names)
            self.assertNotIn("", names)
            import shutil, subprocess  # noqa: E401
            if not shutil.which("openssl"):
                return
            server.netsec.ensure_certs(d, ["uchet.example.org", "сервер"])     # внешнее имя добавили позже
            r = subprocess.run(["openssl", "verify", "-CAfile", d + "/ca.crt", d + "/server.crt"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
