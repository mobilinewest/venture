"""Разбор цен из Telegram, ручной ввод, названия поставщиков."""
import datetime
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import tg_prices  # noqa: E402

TODAY = datetime.datetime(2026, 12, 26, tzinfo=datetime.timezone.utc)


def post(i, date, text, file=""):
    doc = f'<div class="tgme_widget_message_document_title">{file}</div>' if file else ""
    return (f'<div class="tgme_widget_message" data-post="x/{i}"><a><div class="tgme_widget_message_text js-message_reply_text">старая 1$</div></a>'
            f'<div class="tgme_widget_message_text js-message_text">{text}</div>{doc}<time datetime="{date}T10:00:00+00:00"></time></div>')


class Parse(unittest.TestCase):
    def one(self, text):
        return tg_prices.parse_prices(text)

    def test_formats(self):
        self.assertEqual(self.one("DS-2CD1043G0-I 4MP — 35$"), [("DS-2CD1043G0-I 4MP", 35.0, None)])
        self.assertEqual(self.one("Коммутатор PoE 8 портов - 450 000 сум"), [("Коммутатор PoE 8 портов", None, 450000.0)])
        self.assertEqual(self.one("SSD 512GB Kingston ..... 1,2 млн сум"), [("SSD 512GB Kingston", None, 1200000.0)])
        self.assertEqual(self.one("NVR DS-7616NI 1.250$"), [("NVR DS-7616NI", 1250.0, None)])
        self.assertEqual(self.one("HL-IPC-B169HAA 78уе"), [("HL-IPC-B169HAA", 78.0, None)])

    def test_title_above_price(self):
        self.assertEqual(self.one("Macbook Air 13 M5\n\nSilver\n\n2 dona bor\nPrice : 1200 $"), [("Macbook Air 13 M5", 1200.0, None)])
        self.assertEqual(self.one("HUAWEI MateBook Fold\n• Storage: 1 TB SSD\nPrice: 4050$"), [("HUAWEI MateBook Fold", 4050.0, None)])
        self.assertEqual(self.one("Logitech MK270 kombo\nPriice: 19$"), [("Logitech MK270 kombo", 19.0, None)])
        self.assertEqual([n for n, _, _ in self.one("Logitech MX Keys S\nPrice:\n Black 100$\n White 105$")],
                         ["Logitech MX Keys S (Black)", "Logitech MX Keys S (White)"])

    def test_not_a_price(self):
        self.assertEqual(self.one("Доставка бесплатно\nЗвоните +998 90 123 45 67"), [])
        self.assertEqual(self.one("Dasturda qanday qatnashishingiz mumkin KSSdan sotib olgan har 2 400 000 so'm"), [])


class Channels(unittest.TestCase):
    pages = {None: post(50, "2026-12-20", "<b>DS-2CD1043</b><br/>Цена: 33$") + post(51, "2026-12-22", "Прайс", "Price.xlsx"),
             "50": post(30, "2026-11-01", "DS-2CD1043 40$<br>HDD 2TB 75$") + post(31, "2026-08-01", "Старьё AB-100 5$")}

    def fetch(self, url):
        if "closed" in url:
            return "<html></html>"
        return self.pages.get(url.split("before=")[1] if "before=" in url else None, "")

    def test_newest_price_wins_and_old_posts_skipped(self):
        data = tg_prices.update({}, ["good", "closed"], self.fetch, TODAY)
        self.assertEqual({r["name"]: r["usd"] for r in data["items"]}, {"DS-2CD1043": 33.0, "HDD 2TB": 75.0})
        self.assertEqual(data["channels"]["good"]["files"][0]["name"], "Price.xlsx")
        self.assertFalse(data["channels"]["closed"]["ok"])

    def test_old_prices_survive_outage_and_manual_entry(self):
        data = tg_prices.update({}, ["good"], self.fetch, TODAY)
        data, n = tg_prices.add_manual(data, "Darian", "ИБП 1000VA 60$")

        def down(url):
            raise ValueError("нет сети")

        self.assertEqual(n, 1)
        self.assertEqual(len(tg_prices.update(data, ["good"], down, TODAY)["items"]), 3)

    def test_channel_names(self):
        self.assertEqual(tg_prices.channel_names("https://t.me/darianhikvision, @agecomputer\nt.me/s/prosonic_uz"),
                         ["darianhikvision", "agecomputer", "prosonic_uz"])
        self.assertEqual(tg_prices.channel_names(""), tg_prices.CHANNELS)

    def test_patch_escapes_script_end(self):
        js = tg_prices.katalog_patch({"items": [{"src": "a", "name": "</script>x", "usd": 1, "uzs": None, "date": "2026-12-01"}]})
        self.assertNotIn("</script>", js)


class Suppliers(unittest.TestCase):
    def test_source_name(self):
        try:
            import katalog_build
        except ImportError:
            self.skipTest("нет openpyxl/pillow")
        for name, src in {"prosonic_uz Price List 17.12.26.xlsx": "Prosonic", "Price of Age Computers.xlsx": "Age Computers",
                          "darianlaptop price.xlsx": "DARIAN Laptop", "DARIAN_HIKVISION_PRICE_5.xlsx": "DARIAN",
                          "Прайс Техно 01.12.2026 (2).xlsx": "Прайс Техно"}.items():
            self.assertEqual(katalog_build.source_name(name), src, name)


if __name__ == "__main__":
    unittest.main()
