"""Сервер и программа целиком: временная база на 127.0.0.1, без фоновых задач и без интернета."""
import base64
import json
import pathlib
import shutil
import os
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


class App(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = pathlib.Path(cls.tmp.name)
        server.CHAT_DIR, server.CERT_DIR, server.log = d / "chat", d / "certs", lambda *a: None
        cls.store = server.Store(str(d / "test.sqlite"))
        handler = server.make_handler(cls.store)
        handler.log_message = lambda *a: None
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.srv.daemon_threads = True
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_port}/"
        r = cls.call("api/setup", {"login": "admin", "password": "secret-password-1", "name": "Тест"})
        cls.cookie = r.headers["Set-Cookie"].split(";")[0]

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.tmp.cleanup()

    @classmethod
    def call(cls, path, body=None, cookie=""):
        req = urllib.request.Request(cls.url + path, data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "Cookie": cookie})
        return urllib.request.urlopen(req, timeout=20)

    def test_prices_need_login(self):
        for path, body in (("api/prices/status", None), ("api/prices/manual", {"text": "X1 5$"})):
            with self.assertRaises(urllib.error.HTTPError) as e:
                self.call(path, body)
            self.assertIn(e.exception.code, (401, 403, 404))

    def test_manual_price_reaches_catalog(self):
        got = json.load(self.call("api/prices/manual", {"source": "Darian", "text": "DS-TEST-777 35$"}, self.cookie))
        self.assertEqual(got["count"], 1)
        self.assertIn("DS-TEST-777", self.call("katalog.js", cookie=self.cookie).read().decode())
        self.call("api/prices/forget", {"src": "Вручную: Darian"}, self.cookie)
        self.assertNotIn("DS-TEST-777", self.call("katalog.js", cookie=self.cookie).read().decode())

    def node_check(self, script, *args):
        node = shutil.which("node")
        if not node or subprocess.run([node, "-e", "require.resolve('playwright')"], capture_output=True).returncode:
            self.skipTest("нет node/playwright")
        r = subprocess.run([node, str(HERE / script), self.url, *args], capture_output=True, text=True, timeout=600)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_roles_in_browser(self):
        """Под каждой ролью открываются все экраны; урезанные данные не теряются при сохранении."""
        self.node_check("roles_checks.js")

    def test_big_pdf_is_read_in_parts(self):
        """Большой проект режется по страницам и ничего не теряется."""
        try:
            from pypdf import PdfReader, PdfWriter
        except ImportError:
            self.skipTest("нет pypdf")
        import base64
        import io
        sys.path.insert(0, str(HERE.parent))
        import server
        def pdf(n):
            w = PdfWriter()
            for _ in range(n):
                w.add_blank_page(200, 200)
            b = io.BytesIO()
            w.write(b)
            return base64.b64encode(b.getvalue()).decode()
        self.assertEqual(server.pdf_job("split", {"data": pdf(12)})[1]["parts"], [])
        code, res = server.pdf_job("split", {"data": pdf(21)})
        self.assertEqual(code, 200, res)
        self.assertEqual([(p["from"], p["to"]) for p in res["parts"]], [(1, 8), (9, 16), (17, 21)])
        self.assertEqual(sum(len(PdfReader(io.BytesIO(base64.b64decode(p["data"]))).pages) for p in res["parts"]), 21)

    def test_floor_drawing(self):
        """Чертёж по этажам: страницы PDF (в т.ч. повёрнутая), точки, магистраль, трассы, печать, помощник."""
        try:
            import pypdfium2  # noqa: F401
            from PIL import Image, ImageDraw
        except ImportError:
            self.skipTest("нет pypdfium2/pillow")
        with tempfile.TemporaryDirectory() as d:
            pages = []
            for n in (1, 2):
                im = Image.new("RGB", (1190, 842), "white")
                g = ImageDraw.Draw(im)
                g.rectangle((100, 100, 1090, 740), outline="black", width=4)
                g.text((120, 120), f"floor {n}", fill="black")
                for x in range(110, 1080, 9):                    # густой чертёж: тяжёлая картинка
                    for y in range(140, 730, 11):
                        g.text((x, y), chr(65 + (x * y) % 26), fill="black")
                pages.append(im)
            pdf = os.path.join(d, "plan.pdf")
            pages[0].save(pdf, save_all=True, append_images=pages[1:])
            import pypdfium2 as pdfium
            doc = pdfium.PdfDocument(pdf)
            doc[1].set_rotation(90)
            turned = os.path.join(d, "plan2.pdf")
            doc.save(turned)
            doc.close()
            self.node_check("drw_checks.js", turned, *filter(None, [os.environ.get("SHOT")]))

    def test_exact_reading_and_points(self):
        """Таблица, подписи на плане и структурная схема читаются из PDF без ИИ; точки встают на свои места."""
        try:
            import pypdfium2 as pdfium
        except ImportError:
            self.skipTest("нет pypdfium2")
        node = shutil.which("node")
        if not node or subprocess.run([node, "-e", "require.resolve('playwright')"], capture_output=True).returncode:
            self.skipTest("нет node/playwright")
        with tempfile.TemporaryDirectory() as d:
            flat, pdf = os.path.join(d, "flat.pdf"), os.path.join(d, "project.pdf")
            r = subprocess.run([node, str(HERE / "make_project.js"), flat], capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            doc = pdfium.PdfDocument(flat)
            for page in doc:
                page.set_rotation(180)
            doc.save(pdf)
            doc.close()
            sys.path.insert(0, str(HERE.parent))
            import pdf_exact
            table, plan, scheme = pdf_exact.read(pathlib.Path(pdf).read_bytes())["pages"][:3]
            self.assertEqual([(x["type"], x["unit"], x["qty"]) for x in table["rows"]],
                             [("DS-TEST-1143", "шт", 5), ("ИП 212-64", "шт", 2), ("UTP Cat 6", "м", 120), ("Д20", "м", 40)])
            self.assertEqual({x["section"] for x in table["rows"]}, {"Видеонаблюдение"})
            marks = {x["t"]: x for x in reversed(plan["labels"])}          # из двух «КМ1» — первая
            self.assertEqual(sorted(marks), ["1BTH1.7", "1BTH1.8", "BIAD1", "BIAD2", "ВН1", "КМ1", "КМ2", "КТ1"])
            self.assertEqual((marks["КМ1"]["c"], marks["КМ2"]["c"], marks["КМ1"]["h"], marks["BIAD1"]["w"], plan["floor"]),
                             ("red", "magenta", 0.8, 3, 1))
            self.assertEqual(sorted((x["floor"], x["k"], x["qty"]) for x in scheme["diagram"]),
                             [(1, "ВН", 3), (1, "КМ", 2), (1, "КМ", 4), (1, "КТ", 1)])
            import server
            pdf_exact_read = lambda b: server.pdf_job("exact", b)
            code, res = pdf_exact_read({"data": base64.b64encode(pathlib.Path(pdf).read_bytes()).decode(), "pages": [2]})
            self.assertEqual((code, [x["n"] for x in res["pages"]]), (200, [2]), res)
            marks = {m["t"]: m for m in res["pages"][0]["labels"]}
            dot = marks["BIAD2"]                # точка переехала с подписи (300;500) на значок (318;522)
            self.assertTrue(abs(dot["x"] - 322.5) < 3 and abs(dot["y"] - 526.5) < 3 and not dot.get("a"), dot)
            self.assertEqual(pdf_exact_read({"data": base64.b64encode(b"not a pdf").decode()})[0], 400)
            self.assertEqual(pdf_exact_read({"data": "eA==", "pages": [1e999]})[0], 400)
            with self.assertRaises(urllib.error.HTTPError) as e:
                self.call("api/pdfexact", {"data": "eA=="})
            self.assertEqual(e.exception.code, 401)
            self.node_check("exact_checks.js", pdf)

    def test_reading_project_and_questions(self):
        """Ответ помощника: без потерь и повторов, вопросы решаются в смете."""
        self.node_check("reading_checks.js")

    def test_estimate_saving_prices_vat_folders(self):
        """Смета: обрыв связи, цены из прайса по формуле, НДС «в том числе», папки заказчиков."""
        self.node_check("smeta_checks.js")

    def test_prices_from_dollars(self):
        """Свой курс, надбавка за безнал и наценка."""
        self.node_check("price_checks.js")

    def test_no_injected_markup_anywhere(self):
        """Ловушка во всех полях: ни один экран и печатная форма не превращают её в разметку."""
        self.node_check("xss_checks.js")

    def test_old_formats_and_rereading_in_browser(self):
        """.xls и .doc читаются; повторное чтение не дублирует; прайс старого формата не стирает других поставщиков."""
        try:
            import openpyxl, xlrd  # noqa: F401
        except ImportError:
            self.skipTest("нет openpyxl/xlrd")
        was = server.KATALOG
        server.KATALOG = pathlib.Path(self.tmp.name) / "katalog.js"     # прайс из теста не трогает рабочий каталог
        shutil.copy(was, server.KATALOG)
        try:
            self.node_check("files_checks.js")
        finally:
            server.KATALOG = was

    def test_price_files_and_catalog(self):
        """Прайсы: .xls, новая книга под именем .xls, поставщики без файлов и после обновления программы."""
        try:
            import openpyxl, xlrd  # noqa: F401
        except ImportError:
            self.skipTest("нет openpyxl/xlrd")
        import io
        import katalog_build
        import oldoffice

        def book(name):
            wb, buf = openpyxl.Workbook(), io.BytesIO()
            wb.active.append(["Наименование", "Цена USD"])
            wb.active.append([name, 10])
            wb.save(buf)
            return buf.getvalue()

        def sources():
            return set(katalog_build.read_out(server.KATALOG)["src"])

        was_kat, was_path = server.KATALOG, self.store.path
        with tempfile.TemporaryDirectory() as tmp:
            d = pathlib.Path(tmp)
            server.KATALOG, self.store.path = d / "katalog.js", str(d / "test.sqlite")
            try:
                shutil.copy(was_kat, server.KATALOG)
                shipped = server.KATALOG.read_bytes()
                base = sources()
                server.save_price(self.store, "Alpha.xls", book("ALPHA-1"))
                self.assertTrue((d / "prices" / "Alpha.xlsx").exists())
                self.assertIsNone(server.rebuild_catalog(self.store, True))
                server.save_price(self.store, "Beta.xls", (HERE / "fixtures" / "price.xls").read_bytes())
                self.assertIsNone(server.rebuild_catalog(self.store, True))
                self.assertEqual(sources(), base | {"Alpha", "Beta"})
                server.KATALOG.write_bytes(shipped)                      # обновление программы принесло свой каталог
                self.assertIsNone(server.rebuild_catalog(self.store))
                self.assertEqual(sources(), base | {"Alpha", "Beta"})
                (d / "prices" / "Beta.xlsx").unlink()                    # файл убрали — поставщик убран
                (d / "prices" / "bad.xls").write_bytes(b"\xd0\xcf\x11\xe0broken")   # один плохой файл не ломает сборку
                self.assertIsNone(server.rebuild_catalog(self.store))
                self.assertEqual(sources(), base | {"Alpha"})
                with self.assertRaises(ValueError):
                    server.save_price(self.store, "Bad.xls", b"\xd0\xcf\x11\xe0broken")
            finally:
                server.KATALOG, self.store.path = was_kat, was_path
        data, cut = oldoffice.xls_to_xlsx((HERE / "fixtures" / "price.xls").read_bytes())
        self.assertEqual((cut, openpyxl.load_workbook(io.BytesIO(data)).active["B2"].value), ([], 35))

    def test_old_formats_on_server(self):
        try:
            import xlrd  # noqa: F401
        except ImportError:
            self.skipTest("нет xlrd")
        def post(data):
            return self.call("api/pdfold", {"data": base64.b64encode(data).decode()}, self.cookie)
        got = json.load(post((HERE / "fixtures" / "ved.xls").read_bytes()))
        self.assertEqual(got["sheets"][0]["rows"][4][1], "Ц0802-409-09")
        self.assertEqual(json.load(post((HERE / "fixtures" / "spec.doc").read_bytes()))["tables"][0][1][3], "8")
        for bad in (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 40, b"garbage"):
            with self.assertRaises(urllib.error.HTTPError) as e:
                post(bad)
            self.assertIn(e.exception.code, (400, 500))
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call("api/pdfold", {"data": ""})
        self.assertEqual(e.exception.code, 401)

    def test_in_browser(self):
        self.node_check("app_checks.js")

if __name__ == "__main__":
    unittest.main()
