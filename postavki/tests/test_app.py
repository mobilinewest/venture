"""Сервер и программа целиком: временная база на 127.0.0.1, без фоновых задач и без интернета."""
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
        self.assertEqual(server.pdf_split({"data": pdf(12)})[1]["parts"], [])
        code, res = server.pdf_split({"data": pdf(21)})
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

    def test_reading_project_and_questions(self):
        """Ответ помощника: без потерь и повторов, вопросы решаются в смете."""
        self.node_check("reading_checks.js")

    def test_prices_from_dollars(self):
        """Свой курс, надбавка за безнал и наценка."""
        self.node_check("price_checks.js")

    def test_no_injected_markup_anywhere(self):
        """Ловушка во всех полях: ни один экран и печатная форма не превращают её в разметку."""
        self.node_check("xss_checks.js")

    def test_in_browser(self):
        self.node_check("app_checks.js")

if __name__ == "__main__":
    unittest.main()
