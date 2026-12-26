#!/usr/bin/env python3
"""Проверка, изменились ли источники норм. Запуск: python3 tools/check_normy.py [--save]
Сравнивает отпечатки текста страниц с tools/normy_manifest.json. Код 0 — без изменений,
1 — есть изменения, 2 — какой-то источник не открылся (тогда «без изменений» говорить нельзя)."""
import hashlib, html, json, re, subprocess, sys, pathlib
SOURCES = {
    "ШНК 2.04.09-21 (основной текст)": "https://lex.uz/docs/7304080",
    "ШНК 2.04.09-21 (изменения 01/2-12 от 02.04.2026)": "https://lex.uz/docs/-8209309",
    "smeta.yechim.co.uz — ШНК 4.17, сборник 10 (оборудование связи)": "https://smeta.yechim.co.uz/catalog/shnk-4-17/10/01/001",
}
M = pathlib.Path(__file__).with_name("normy_manifest.json")
def text(url):
    r = subprocess.run(["curl", "-sS", "-f", "-L", "-m", "180", url], capture_output=True)
    if r.returncode: raise OSError(r.stderr.decode(errors="ignore").strip()[:200])
    t = r.stdout.decode("utf-8", "ignore")
    # у smeta.yechim сравниваем только таблицы норм; у lex.uz — весь видимый текст между первым и последним
    # элементом документа (меню и счётчики вокруг меняются сами по себе)
    if "lex.uz" in url:
        t = re.sub(r"(?s)<(script|style).*?</\1>", " ", t)
        first, last = t.find("lx_elem"), t.rfind("lx_elem")
        if first < 0: raise OSError("на странице не найден текст документа")
        t = "<" + t[first:t.find("</div>", last) + 6]
    else:
        t = " ".join(re.findall(r"(?s)<table.*?</table>", t))
    t = re.sub(r"(?s)<(script|style).*?</\1>", " ", t)
    t = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", t))).strip()
    if len(t) < 300: raise OSError(f"на странице не найден текст документа ({len(t)} симв.)")
    return t
def main():
    old = json.loads(M.read_text(encoding="utf-8")) if M.exists() else {}
    new, changed, failed = {}, [], []
    for name, url in SOURCES.items():
        try: t = text(url)
        except OSError as e: failed.append(f"{name}: {e}"); new[name] = old.get(name); continue
        new[name] = {"url": url, "chars": len(t), "sha256": hashlib.sha256(t.encode()).hexdigest()}
        if (old.get(name) or {}).get("sha256") != new[name]["sha256"]: changed.append(f"{name}: {url}")
    for x in changed: print("ИЗМЕНИЛОСЬ:", x)
    for x in failed: print("НЕ ОТКРЫЛОСЬ:", x)
    if not changed and not failed: print("Без изменений:", len(new), "источника")
    if "--save" in sys.argv: M.write_text(json.dumps(new, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    sys.exit(2 if failed else 1 if changed else 0)
main()
