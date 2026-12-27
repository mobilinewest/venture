"""Вредные и очень большие PDF. Файлы делаются здесь же, по одному на способ навредить.

Требование одно: на любой файл сервер отвечает (данными или отказом) за отведённое время, после этого читает
обычный PDF и не оставляет временных файлов. Большой файл читается по частям, без отказа.
"""
import base64
import glob
import json
import os
import pathlib
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import zlib
from http.server import ThreadingHTTPServer

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import server  # noqa: E402

ROUTES = ("text", "norms", "pages", "exact", "split")
TEXT = "BT /F1 12 Tf " + "".join(f"1 0 0 1 60 {700 - 20 * i} Tm (Line {i} test 100) Tj " for i in range(6)) + "ET"


def flate(chunk, times):
    packer, out = zlib.compressobj(9), bytearray()
    for _ in range(times):
        out += packer.compress(chunk)
    return bytes(out + packer.flush())


def hostile():
    plain = server.sample_pdf([TEXT])
    broken_page = server.sample_pdf([TEXT, "q " * 10, TEXT]).replace(b"/Contents 6 0 R", b"/Contents 1 0 R")
    yield "бомба распаковки", server.sample_pdf([flate(b" " * 1_000_000, 1500)], stream_dict="/Filter /FlateDecode ")
    yield "миллионы линий", server.sample_pdf([flate(b"0 0 m 500 500 l S " * 10_000, 400)], stream_dict="/Filter /FlateDecode ")
    yield "форма вызывает сама себя", server.sample_pdf(["/X Do"], extra=[
        "<< /Type /XObject /Subtype /Form /BBox [0 0 9 9] /Resources << /XObject << /X 6 0 R >> >> /Length 6 >>\nstream\n/X Do\n\nendstream"]).replace(
        b"/Resources << /Font", b"/Resources << /XObject << /X 6 0 R >> /Font")
    yield "кольцо в дереве страниц", plain.replace(b"/Kids [3 0 R]", b"/Kids [2 0 R]")
    yield "гигантский лист", plain.replace(b"[0 0 595 842]", b"[0 0 9999999 9999999]")
    yield "гигантская картинка", server.sample_pdf(["q 500 0 0 500 0 0 cm /I Do Q"], extra=[
        "<< /Type /XObject /Subtype /Image /Width 200000 /Height 200000 /ColorSpace /DeviceRGB /BitsPerComponent 8 /Length 3 >>\nstream\nabc\nendstream"]).replace(
        b"/Resources << /Font", b"/Resources << /XObject << /I 6 0 R >> /Font")
    yield "ложное число страниц", plain.replace(b"/Count 1", b"/Count 99999999")
    yield "битое оглавление", plain[:plain.rindex(b"xref")] + b"xref\n0 1\nstartxref\n99999999\n%%EOF"
    yield "обрезанный файл", plain[:len(plain) // 2]
    yield "ложный пароль", plain.replace(b"/Root 1 0 R", b"/Root 1 0 R /Encrypt 1 0 R /ID [(a)(a)]")
    yield "одна страница из трёх испорчена", broken_page
    yield "случайные байты", b"%PDF-1.7\n" + bytes((i * 131 + 7) % 251 for i in range(200_000))


class Hostile(unittest.TestCase):
    def setUp(self):
        self.saved = server.PDF_PART_SECONDS, server.PDF_TOTAL_SECONDS, server.PDF_CHUNK
        server.PDF_PART_SECONDS, server.PDF_TOTAL_SECONDS = 20, 45

    def tearDown(self):
        server.PDF_PART_SECONDS, server.PDF_TOTAL_SECONDS, server.PDF_CHUNK = self.saved

    def job(self, kind, data, **body):
        return server.pdf_job(kind, {"data": base64.b64encode(data).decode(), **body})

    def temp_files(self):
        return set(glob.glob(os.path.join(server.pdf_temp(), "*")))

    def test_every_hostile_file_gets_an_answer(self):
        before = self.temp_files()
        for name, data in hostile():
            for kind in ROUTES:
                with self.subTest(name=name, route=kind):
                    start = time.monotonic()
                    code, res = self.job(kind, data)
                    self.assertIn(code, (200, 400), res)
                    self.assertLess(time.monotonic() - start, 90)
        code, res = self.job("text", server.sample_pdf([TEXT]))
        self.assertEqual((code, "Line 5 test 100" in res["pages"][0]), (200, True), res)
        self.assertEqual(self.temp_files() - before, set())

    def test_forged_page_count_does_not_eat_memory(self):
        real = server._pdf_process

        def huge(kind, path, args, seconds):
            return (200, {"total": 2_000_000_000}) if kind == "info" else real(kind, path, args, seconds)
        server._pdf_process = huge
        try:
            for kind in ROUTES:
                code, res = self.job(kind, server.sample_pdf([TEXT]))
                self.assertEqual(code, 400, res)
        finally:
            server._pdf_process = real

    def test_big_file_is_read_in_parts_and_loses_nothing(self):
        data = server.sample_pdf([TEXT.replace("Line 0", f"Page {n}") for n in range(1, 66)])
        whole = {kind: self.job(kind, data)[1] for kind in ("text", "exact")}
        server.PDF_CHUNK = 4
        for kind in ("text", "exact"):
            code, res = self.job(kind, data)
            self.assertEqual((code, res["unread"], len(res["pages"])), (200, [], 65), res)
            self.assertEqual(res, whole[kind])
        self.assertIn("Page 65", whole["text"]["pages"][64])
        code, res = self.job("pages", data)
        self.assertEqual((code, len(res["pages"])), (200, 65))

    def test_one_bad_page_does_not_lose_the_others(self):
        data = server.sample_pdf([TEXT, TEXT, TEXT])          # «плохая» — вторая
        real = server._pdf_process

        def fail_on_page_two(kind, path, args, seconds):
            if 2 in args.get("pages", []):
                return 400, {"error": server.PDF_BROKEN}
            return real(kind, path, args, seconds)
        server._pdf_process = fail_on_page_two
        try:
            for kind in ("text", "exact"):
                code, res = self.job(kind, data)
                self.assertEqual((code, res["unread"]), (200, [2]), res)
                self.assertEqual(len(res["pages"]), 3 if kind == "text" else 2)
        finally:
            server._pdf_process = real

    def test_thumbnails_cover_every_page(self):
        code, res = self.job("pages", server.sample_pdf([TEXT] * 230))
        self.assertEqual((code, [p["page"] for p in res["pages"]], res["unread"]), (200, list(range(1, 231)), []))

    def test_heavy_file_is_split_for_the_assistant_by_size(self):
        filler = "% " + "x" * 9_000_000 + "\n"
        code, res = self.job("split", server.sample_pdf([filler + TEXT] * 5))
        self.assertEqual((code, res["unread"]), (200, []), str(res)[:200])
        self.assertEqual([n for p in res["parts"] for n in range(p["from"], p["to"] + 1)], [1, 2, 3, 4, 5])
        self.assertTrue(all(len(base64.b64decode(p["data"])) <= server.AI_PART_MAX for p in res["parts"]))
        code, res = self.job("split", server.sample_pdf([TEXT, "% " + "x" * 25_000_000 + "\n" + TEXT]))
        self.assertEqual((code, res["unread"], [p["from"] for p in res["parts"]]), (200, [2], [1]))

    def test_file_over_the_old_limit_is_accepted(self):
        data = server.sample_pdf([TEXT], extra=["<< /Length 45000000 >>\nstream\n" + "0" * 45_000_000 + "\nendstream"])
        code, res = self.job("text", data)
        self.assertEqual((code, "Line 5" in res["pages"][0]), (200, True), str(res)[:200])


class OverHttp(unittest.TestCase):
    """Те же файлы — через адреса сервера, и всё это время сервер должен отвечать другим.

    UCHET_URL и UCHET_PASSWORD направляют проверку на уже установленный сервер (так делает проверка на Windows);
    без них поднимается временный.
    """

    @classmethod
    def setUpClass(cls):
        cls.url, password, cls.srv = os.environ.get("UCHET_URL"), os.environ.get("UCHET_PASSWORD"), None
        cls.saved = server.PDF_PART_SECONDS, server.PDF_TOTAL_SECONDS
        if not cls.url:
            cls.tmp = tempfile.TemporaryDirectory()
            server.log = lambda *a: None
            server.PDF_PART_SECONDS, server.PDF_TOTAL_SECONDS = 20, 45
            handler = server.make_handler(server.Store(str(pathlib.Path(cls.tmp.name) / "test.sqlite")))
            handler.log_message = lambda *a: None
            cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
            cls.srv.daemon_threads = True
            threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
            cls.url, password = f"http://127.0.0.1:{cls.srv.server_port}", "secret-password-1"
            cls.post("api/setup", {"login": "admin", "password": password, "name": "Тест"}, "")
        cls.cookie = cls.post("api/login", {"login": "admin", "password": password}, "")[2]

    @classmethod
    def tearDownClass(cls):
        server.PDF_PART_SECONDS, server.PDF_TOTAL_SECONDS = cls.saved
        if cls.srv:
            cls.srv.shutdown()
            cls.srv.server_close()
            cls.tmp.cleanup()

    @classmethod
    def post(cls, path, body, cookie):
        req = urllib.request.Request(f"{cls.url}/{path}", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "Cookie": cookie})
        try:
            r = urllib.request.urlopen(req, timeout=900)
        except urllib.error.HTTPError as e:
            r = e
        with r:
            return r.status, json.loads(r.read()), (r.headers.get("Set-Cookie") or "").split(";")[0]

    def test_server_answers_others_while_reading_hostile_files(self):
        slowest, stop, failures = [0.0], threading.Event(), []

        def ping():
            while not stop.is_set():
                start = time.monotonic()
                try:
                    urllib.request.urlopen(f"{self.url}/api/ping", timeout=30).close()
                except OSError as e:
                    failures.append(str(e))
                slowest[0] = max(slowest[0], time.monotonic() - start)
                stop.wait(0.3)
        watcher = threading.Thread(target=ping, daemon=True)
        watcher.start()
        try:
            for name, data in hostile():
                body = {"data": base64.b64encode(data).decode()}
                for kind in ROUTES:
                    with self.subTest(name=name, route=kind):
                        code, res, _ = self.post("api/pdf" + kind, body, self.cookie)
                        self.assertIn(code, (200, 400), res)
        finally:
            stop.set()
            watcher.join(40)
        self.assertEqual(failures, [])
        self.assertLess(slowest[0], 10)
        code, res, _ = self.post("api/pdftext", {"data": base64.b64encode(server.sample_pdf([TEXT])).decode()}, self.cookie)
        self.assertEqual((code, "Line 5 test 100" in res["pages"][0]), (200, True), res)
        if sys.platform == "linux" and self.srv:
            import resource
            self.assertLess(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, 1_500_000)      # КБ: память сервера


if __name__ == "__main__":
    unittest.main()
