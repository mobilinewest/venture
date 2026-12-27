"""Вредные и очень большие PDF. Файлы делаются здесь же, по одному на способ навредить.

Требование одно: на любой файл сервер отвечает (данными или отказом) за отведённое время, после этого читает
обычный PDF и не оставляет временных файлов. Большой файл читается по частям, без отказа.
"""
import base64
import glob
import os
import pathlib
import sys
import tempfile
import time
import unittest
import zlib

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

    def test_file_over_the_old_limit_is_accepted(self):
        data = server.sample_pdf([TEXT], extra=["<< /Length 45000000 >>\nstream\n" + "0" * 45_000_000 + "\nendstream"])
        code, res = self.job("text", data)
        self.assertEqual((code, "Line 5" in res["pages"][0]), (200, True), str(res)[:200])


if __name__ == "__main__":
    unittest.main()
