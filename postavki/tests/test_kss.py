"""Каталог kss.uz: разбор, защита от чужих адресов, добавление к прайсам и расписание. Без интернета."""
import io
import json
import pathlib
import shutil
import sys
import tempfile
import time
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import kss_prices  # noqa: E402


def listing(n, image="https://kss.uz/i.jpg"):
    return json.dumps([{"name": f"DS-TEST-{i}", "title_ru": f"Камера <b>{i}</b>", "price": 1000 * i, "brand": "Hikvision",
                        "categoryName": "Камеры", "specs": {"Тип": "IP"}, "imageUrl": image} for i in range(n)]).encode()


class Kss(unittest.TestCase):
    def test_only_own_site(self):
        for bad in ("http://kss.uz/a", "https://evil.uz/a", "https://kss.uz.evil.uz/a", "file:///etc/passwd", "https://kss.uz@evil.uz/a"):
            self.assertFalse(kss_prices.ours(bad), bad)
            with self.assertRaises(ValueError):
                kss_prices.fetch(bad, 10)
        self.assertTrue(kss_prices.ours("https://kss.uz/wp-content/x.jpg"))
        items = kss_prices.parse(listing(2, "https://evil.uz/i.jpg"))
        self.assertEqual((items[1]["image"], items[0]["price"], items[1]["name"]), ("", None, "Камера b 1 /b"))

    def test_sync_adds_source_and_keeps_old_on_failure(self):
        try:
            import openpyxl
            from PIL import Image
        except ImportError:
            self.skipTest("нет openpyxl/pillow")
        import katalog_build
        import server
        pic = io.BytesIO()
        Image.new("RGB", (300, 300), "red").save(pic, "JPEG")
        answers = [listing(150)]

        def get(url, limit, timeout=0):
            return answers[0] if url == kss_prices.URL else pic.getvalue()

        was = server.KATALOG, server.log, kss_prices.sync.__defaults__
        with tempfile.TemporaryDirectory() as tmp:
            d = pathlib.Path(tmp)
            server.KATALOG, server.log = d / "katalog.js", lambda *a: None
            kss_prices.sync.__defaults__ = (get, 0, lambda *a: None)
            try:
                shutil.copy(was[0], server.KATALOG)
                before = katalog_build.read_out(server.KATALOG)["src"]
                store = server.Store(str(d / "db.sqlite"))
                self.assertIsNone(server.update_kss(store))
                k = katalog_build.read_out(server.KATALOG)
                self.assertEqual(set(k["src"]), set(before) | {"KSS.uz"})
                rows = [r for r in k["items"] if r[0] == "KSS.uz"]
                self.assertEqual((len(rows), rows[5][3], rows[5][4], rows[5][7] is not None), (150, None, 5000, True))
                self.assertEqual({s: v["cnt"] for s, v in k["src"].items() if s != "KSS.uz"}, {s: v["cnt"] for s, v in before.items()})
                answers[0] = listing(3)                                   # сайт отдал мусор — прежний каталог остаётся
                self.assertIn("не изменён", server.update_kss(store))
                self.assertEqual(katalog_build.read_out(server.KATALOG)["src"]["KSS.uz"]["cnt"], 150)
                (d / "prices").mkdir()                                    # был прайс в папке, потом папка опустела
                wb = openpyxl.Workbook()
                wb.active.append(["Наименование", "Цена USD"])
                wb.active.append(["ALPHA-1", 10])
                wb.save(d / "prices" / "Alpha.xlsx")
                answers[0] = listing(150)
                self.assertIsNone(server.update_kss(store))
                (d / "prices" / "Alpha.xlsx").unlink()
                self.assertIn("нет файлов", server.update_kss(store))
                self.assertIn("Alpha", katalog_build.read_out(server.KATALOG)["src"])
                info, now = store.meta("kss"), time.time()
                self.assertTrue(info["error"] and info["ok"])
                self.assertFalse(server.kss_due(info, now + 86400))
                self.assertTrue(server.kss_due(info, now + 4 * 86400))
            finally:
                server.KATALOG, server.log, kss_prices.sync.__defaults__ = was


if __name__ == "__main__":
    unittest.main()
