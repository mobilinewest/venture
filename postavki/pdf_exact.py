"""Точное чтение проектного PDF без ИИ: таблицы спецификаций, подписи приборов на планах и структурная схема.

Берётся только то, что в файле записано текстом и линиями (экспорт из AutoCAD); ничего не угадывается.
Страницы без текста (сканы) перечисляются отдельно, чтобы их никто не считал прочитанными.
Координаты — в точках видимого листа: начало слева сверху, поворот страницы учтён.
"""
import json
import re
import sys
import time

try:
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw
except ImportError:
    if __name__ != "__main__":
        raise
    sys.exit(3)

MAX_PAGES = 300
MAX_OBJECTS = 400_000          # на странице: больше — линии и цвета не разбираются
MAX_RUNS = 20_000
MAX_COLUMNS = 40
MAX_MARKS = 3_000
MAX_PER_CELL = 50               # значков в одной клетке листа
MAX_CHARS = 60_000
MAX_SEGMENTS = 300_000
MAX_SECONDS = 45                # дольше не держим общий замок PDF: остальное помечается непрочитанным

# латинские буквы, которые в подписях пишут вместо русских, и наоборот
_LOOK = str.maketrans("ABEKMHOPCTX", "АВЕКМНОРСТХ")
LABEL = re.compile(r"(?<![0-9A-Za-zА-Яа-я])(КМ|КТ|ВН) ?(\d{1,4})(?![0-9])")
SOUE = re.compile(r"(?<![0-9A-Za-z])BIAD ?(\d{1,3})(?![0-9])")
FIRE = re.compile(r"(\d)B(TH|TM|IAS|IAL)(?:S?\d{0,2})?\.(\d{1,4})(?![0-9])")
HEIGHT = re.compile(r"h\s?=\s?(\d(?:[.,]\d)?)")
PART = re.compile(r"Раздел ?[-–] ?([А-ЯЁ]{1,5})(?![А-Яа-яЁё])")     # штамп листа
NUM = re.compile(r"^\d+(?:[.,]\d+)?$")


def _display(rot, w, h):
    """Перевод координат PDF (начало снизу слева, до поворота) в координаты видимого листа."""
    if rot == 90:
        return lambda x, y: (y, x)
    if rot == 180:
        return lambda x, y: (w - x, y)
    if rot == 270:
        return lambda x, y: (w - y, h - x)
    return lambda x, y: (x, h - y)


def _box(to, l, b, r, t):
    x1, y1 = to(l, b)
    x2, y2 = to(r, t)
    return min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)


def _runs(page, to):
    """Куски текста с рамками: [(x0, y0, x1, y1, текст)]."""
    tp = page.get_textpage()
    out = []
    for i in range(min(tp.count_rects(), MAX_RUNS)):
        l, b, r, t = tp.get_rect(i)
        s = " ".join(tp.get_text_bounded(l, b, r, t).split())
        if s:
            out.append((*_box(to, l, b, r, t), s))
    return out


def _rules(paths, to):
    """Отрезки разграфки. Рамки таблиц часто нарисованы одним контуром из многих линий — разбираем по отрезкам."""
    horiz, vert = [], []                                   # (y, x0, x1) и (x, y0, y1)
    x, y = raw.c_float(), raw.c_float()
    budget = MAX_SEGMENTS
    for p in paths:
        obj = p[4]
        n = raw.FPDFPath_CountSegments(obj)
        if n < 2 or budget <= 0:
            continue
        budget -= n
        mat = _mul(_matrix(obj), p[5])
        start = prev = None
        for i in range(min(n, 5000)):
            seg = raw.FPDFPath_GetPathSegment(obj, i)
            if not raw.FPDFPathSegment_GetPoint(seg, x, y):
                continue
            px = mat[0] * x.value + mat[2] * y.value + mat[4]
            py = mat[1] * x.value + mat[3] * y.value + mat[5]
            cur = to(px, py)
            kind = raw.FPDFPathSegment_GetType(seg)
            ends = []
            if kind == raw.FPDF_SEGMENT_MOVETO:
                start = cur
            elif prev is not None:
                ends.append((prev, cur))
            if raw.FPDFPathSegment_GetClose(seg) and start is not None:
                ends.append((cur, start))
            for (ax, ay), (bx, by) in ends:
                if abs(ay - by) < 0.8 and abs(ax - bx) > 8:
                    horiz.append((ay, min(ax, bx), max(ax, bx)))
                elif abs(ax - bx) < 0.8 and abs(ay - by) > 6:
                    vert.append((ax, min(ay, by), max(ay, by)))
            prev = cur
    # линии, нарисованные тонкими закрашенными прямоугольниками
    horiz += [(p[1], p[0], p[2]) for p in paths if p[3] - p[1] < 1.6 and p[2] - p[0] > 8]
    vert += [(p[0], p[1], p[3]) for p in paths if p[2] - p[0] < 1.6 and p[3] - p[1] > 6]
    return horiz, vert


def _chars(page, to):
    """Весь текст страницы одной строкой и рамка каждого символа (None — служебный перенос)."""
    tp = page.get_textpage()
    n = min(tp.count_chars(), MAX_CHARS)
    text, boxes = [], []
    for i in range(n):
        code = raw.FPDFText_GetUnicode(tp.raw, i) or 32
        ch = chr(code) if not 0xD800 <= code <= 0xDFFF and code <= 0x10FFFF else "?"
        if ch in "\r\n\t\xa0":
            ch = "\n" if ch in "\r\n" else " "
        box = None
        if ch.strip():
            try:
                box = _box(to, *tp.get_charbox(i))
            except pdfium.PdfiumError:
                box = None
        text.append(ch)
        boxes.append(box)
    return "".join(text), boxes


def _span(boxes, a, b):
    bs = [x for x in boxes[a:b] if x]
    return (min(x[0] for x in bs), min(x[1] for x in bs), max(x[2] for x in bs), max(x[3] for x in bs)) if bs else None


def _mul(a, b):
    """Матрицы PDF (a, b, c, d, e, f): сначала a, потом b."""
    return (a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3], a[2] * b[0] + a[3] * b[2], a[2] * b[1] + a[3] * b[3],
            a[4] * b[0] + a[5] * b[2] + b[4], a[4] * b[1] + a[5] * b[3] + b[5])


def _matrix(obj):
    m = raw.FS_MATRIX()
    return (m.a, m.b, m.c, m.d, m.e, m.f) if raw.FPDFPageObj_GetMatrix(obj, m) else (1, 0, 0, 1, 0, 0)


def _objects(page):
    """Все линии листа с матрицей вложенных блоков (форм): [(объект, матрица блока)]."""
    stack = [(raw.FPDFPage_CountObjects(page.raw), lambda i: raw.FPDFPage_GetObject(page.raw, i), (1, 0, 0, 1, 0, 0), 0)]
    seen = 0
    while stack:
        count, get, outer, depth = stack.pop()
        for i in range(count):
            seen += 1
            if seen > MAX_OBJECTS:
                return
            obj = get(i)
            kind = raw.FPDFPageObj_GetType(obj)
            if kind == raw.FPDF_PAGEOBJ_PATH:
                yield obj, outer
            elif kind == raw.FPDF_PAGEOBJ_FORM and depth < 4:
                stack.append((raw.FPDFFormObj_CountObjects(obj), lambda j, form=obj: raw.FPDFFormObj_GetObject(form, j),
                              _mul(_matrix(obj), outer), depth + 1))


def _paths(page, to):
    """Линии и значки листа: [(x0, y0, x1, y1, объект, матрица блока)]."""
    out = []
    l, b, r, t = (raw.c_float() for _ in range(4))
    for obj, m in _objects(page):
        if not raw.FPDFPageObj_GetBounds(obj, l, b, r, t):
            continue
        xs, ys = zip(*((m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5])
                       for x in (l.value, r.value) for y in (b.value, t.value)))
        out.append((*_box(to, min(xs), min(ys), max(xs), max(ys)), obj, m))
    return out


def _color(obj):
    """'red' — красный, 'magenta' — сиреневый, иначе None."""
    c = [raw.c_uint() for _ in range(4)]
    for get in (raw.FPDFPageObj_GetStrokeColor, raw.FPDFPageObj_GetFillColor):
        if not get(obj, *c):
            continue
        r, g, b = c[0].value, c[1].value, c[2].value
        if r > 170 and g < 90:
            if b > 170:
                return "magenta"
            if b < 90:
                return "red"
    return None


def _merge(vals, gap=1.6):
    out = []
    for v in sorted(vals):
        if not out or v - out[-1] > gap:
            out.append(v)
    return out


def _cell(text, boxes, idx):
    """Текст ячейки по номерам символов: куски как в файле, строки сверху вниз, куски слева направо."""
    parts, prev = [], None                                 # [x0, y0, x1, y1, текст, пробел перед куском]
    for i in idx:
        x0, y0, x1, y1 = b = boxes[i]
        gap = prev is not None and any(boxes[j] is None for j in range(prev + 1, i))
        last = boxes[prev] if prev is not None else None
        if last and x0 >= last[0] - 0.5 and x0 - last[2] < 6 and y0 <= last[3] + 1 and y1 >= last[1] - 1:
            part = parts[-1]
            if gap or x0 - last[2] > max(1.8, 0.45 * (part[3] - part[1])):
                part[4] += " "
            part[0], part[1], part[2], part[3] = min(part[0], x0), min(part[1], y0), max(part[2], x1), max(part[3], y1)
            part[4] += text[i]
        else:
            parts.append([*b, text[i], gap])
        prev = i
    lines = []
    for p in sorted(parts, key=lambda p: ((p[1] + p[3]) / 2, p[0])):
        line = next((ln for ln in lines if p[1] <= ln[1] + 1 and p[3] >= ln[0] - 1 and abs((p[1] + p[3]) / 2 - ln[3]) < 6), None)
        if line:
            line[0], line[1] = min(line[0], p[1]), max(line[1], p[3])
            line[2].append(p)
        else:
            lines.append([p[1], p[3], [p], (p[1] + p[3]) / 2])
    out = []
    for ln in lines:
        s, end = "", None
        for p in sorted(ln[2], key=lambda p: p[0]):
            if end is not None and (p[5] or p[0] - end > 1.4):
                s += " "
            s, end = s + p[4], p[2]
        out.append(s)
    return " ".join(" ".join(out).split())


def _words(boxes, cols):
    """Слова листа [(номера символов)]: надпись, вылезшая за черту графы, остаётся в своей графе целиком."""
    out, prev = [], None
    for i, b in enumerate(boxes):
        if not b:
            continue
        a = boxes[prev] if prev is not None else None
        gap = b[0] - a[2] if a else 0
        joined = (a and prev == i - 1 and b[0] >= a[0] - 0.5 and b[1] <= a[3] + 1 and b[3] >= a[1] - 1
                  and gap < 0.5 * max(a[3] - a[1], b[3] - b[1])
                  and not (gap > 1.5 and any(a[2] - 0.5 <= x <= b[0] + 0.5 for x in cols)))
        if joined:
            out[-1].append(i)
        else:
            out.append([i])
        prev = i
    return out


def _table(text, boxes, runs, horiz, vert, works=False):
    """Строки спецификации из разграфлённой таблицы. Нет таблицы с «Наименование … Кол.» — пусто."""
    heads = [r for r in runs if re.match(r"(?i)наимен", r[4])]
    if not heads:
        return []
    rows = []
    for head in heads[:4]:
        hy = (head[1] + head[3]) / 2
        cols = _merge(x for x, y0, y1 in vert if y0 - 2 <= hy <= y1 + 2)
        if not 4 <= len(cols) <= MAX_COLUMNS:
            continue
        col = lambda x: next((i for i in range(len(cols) - 1) if cols[i] - 0.5 <= x < cols[i + 1]), None)
        # шапка: всё, что между горизонтальными линиями вокруг слова «Наименование»
        name_c = col((head[0] + head[2]) / 2)
        if name_c is None:
            continue
        left, right = cols[name_c], cols[name_c + 1]
        mid = (left + right) / 2
        ys = _merge((y for y, x0, x1 in horiz if x0 <= mid <= x1), 9)        # полоска ниже 9 пт — не строка таблицы
        above = [y for y in ys if y < hy]
        below = [y for y in ys if y > hy]
        if not above or not below:
            continue
        top, bottom = above[-1], below[0]
        words = [(w, (boxes[w[0]][0] + boxes[w[0]][2]) / 2, (boxes[w[0]][1] + boxes[w[0]][3]) / 2) for w in _words(boxes, cols)]

        def band(y0, y1):
            cells = {}
            for w, cx, cy in words:
                if y0 - 0.5 < cy <= y1 + 0.5 and cy > y0 + 0.01 and cols[0] <= cx < cols[-1]:
                    cells.setdefault(col(cx), []).extend(w)
            return {k: _cell(text, boxes, v) for k, v in cells.items() if k is not None}
        titles = {k: v.lower() for k, v in band(top, bottom).items()}

        def find(pattern):
            return next((i for i, t in sorted(titles.items()) if re.search(pattern, t)), None)
        qty_c = find(r"^кол|количес|кол-во")
        unit_c = find(r"^ед\b|^ед\.|единиц")
        type_c = find(r"^тип|марка")
        if qty_c is None or unit_c is None or (type_c is None and not works):   # в спецификации всегда есть «тип» и «ед.»
            continue
        section = ""
        grid = below
        for y0, y1 in zip(grid, grid[1:]):
            if y1 - y0 > 90:                     # таблица кончилась, дальше штамп
                break
            row = band(y0, y1)
            name = row.get(name_c, "")
            qty = row.get(qty_c, "").replace(" ", "")
            unit = row.get(unit_c, "").rstrip(".")
            pair = re.fullmatch(r"\d+(?:[.,]\d+)?/(\d+(?:[.,]\d+)?)", qty)
            if pair and unit.replace(" ", "") == "шт/м":          # лотки: «штук/метров» — в смету идут метры
                qty, unit = pair.group(1), "м"
            if not NUM.match(qty):
                title = " ".join(row[k] for k in sorted(row)).strip()
                tail = re.fullmatch(r"/ ?(\d+)", title)
                if tail and rows and rows[-1]["unit"].replace(" ", "") == "шт/м":
                    rows[-1]["unit"], rows[-1]["qty"] = "м", float(tail.group(1))
                    continue
                if re.fullmatch(r"(\d ?){1,30}", title):
                    continue                      # строка с номерами граф
                if title and len(title) < 160:
                    section = title
                continue
            if not name or re.fullmatch(r"\d+", name) or len(qty) > 12:
                continue
            note_c = len(cols) - 2
            rows.append({"name": name, "type": row.get(type_c, ""), "unit": unit,
                         "qty": float(qty.replace(",", ".")), "section": section,
                         "note": row.get(note_c, "") if note_c > qty_c else ""})
        if rows:
            break
    return rows


def _labels(text, boxes, runs, paths):
    """Подписи приборов на плане с высотой установки, мощностью и цветом значка."""
    out, seen = [], set()
    squares = [p for p in paths if 3 < p[2] - p[0] < 22 and 3 < p[3] - p[1] < 22]
    grid = {}
    for p in squares:
        cell = grid.setdefault((int(p[0] // 30), int(p[1] // 30)), [])
        if len(cell) < MAX_PER_CELL:
            cell.append(p)
    heights = [(m, _span(boxes, *m.span())) for m in HEIGHT.finditer(text)]
    heights = [(float(m.group(1).replace(",", ".")), box) for m, box in heights if box]
    watts = [_span(boxes, *m.span()) for m in re.finditer(r"[ВB][тt]", text)]
    digits = [(m.group(), _span(boxes, *m.span())) for m in re.finditer(r"(?<![0-9A-Za-z])[36](?![0-9.,])", text)]
    ru = text.upper().translate(_LOOK)                        # та же длина: позиции совпадают
    found = [(m.group(1), int(m.group(2)), None, m.span()) for m in LABEL.finditer(ru)]
    found += [("BIAD", int(m.group(1)), None, m.span()) for m in SOUE.finditer(text)]
    found += [({"TH": "ИП", "TM": "ИПР"}.get(m.group(2), "ОПОП"), int(m.group(3)), int(m.group(1)), m.span()) for m in FIRE.finditer(text)]
    for kind, num, floor, (a, b) in found[:MAX_MARKS]:
        box = _span(boxes, a, b)
        if not box:
            continue
        cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        tag = (kind, num, floor, int(cx // 6), int(cy // 6))
        if tag in seen:                                       # одна подпись, напечатанная дважды
            continue
        seen.add(tag)
        item = {"k": kind, "n": num, "t": (kind + str(num)) if floor is None else text[a:b], "x": round(cx, 1), "y": round(cy, 1)}
        near = [(hb[1], v) for v, hb in heights if abs((hb[0] + hb[2]) / 2 - cx) < 18 and -2 < (hb[1] + hb[3]) / 2 - cy < 16]
        if near:
            item["h"] = min(near)[1]
        if kind == "BIAD":
            unit = [w for w in watts if w and abs((w[0] + w[2]) / 2 - cx) < 18 and 2 < (w[1] + w[3]) / 2 - cy < 16]
            if unit:
                u = min(unit, key=lambda w: abs((w[0] + w[2]) / 2 - cx) + w[1])
                left = [(u[0] - db[2], v) for v, db in digits if db and abs((db[1] + db[3]) / 2 - (u[1] + u[3]) / 2) < 3 and -1 < u[0] - db[2] < 6]
                if left:
                    item["w"] = int(min(left)[1])
        if kind == "КМ":
            # значок — ближайший цветной квадрат возле подписи
            best = None
            gx, gy = int(cx // 30), int(cy // 30)
            for i in (gx - 1, gx, gx + 1):
                for j in (gy - 1, gy, gy + 1):
                    for p in grid.get((i, j), []):
                        d = ((p[0] + p[2]) / 2 - cx) ** 2 + ((p[1] + p[3]) / 2 - cy) ** 2
                        if d < 900 and (best is None or d < best[0]):
                            color = _color(p[4])
                            if color:
                                best = (d, color, (p[0] + p[2]) / 2, (p[1] + p[3]) / 2)
            if best:
                item["c"], item["x"], item["y"] = best[1], round(best[2], 1), round(best[3], 1)
        out.append(item)
    _snap(out, squares)
    return out


def _snap(marks, symbols):
    """Ставит точку на значок прибора, а не на подпись. Значки одного вида прибора одного размера; каждый — одной подписи.
    Не нашёлся значок — точка остаётся на подписи и помечается a=1."""
    spots = {}
    for p in symbols:
        cx, cy = (p[0] + p[2]) / 2, (p[1] + p[3]) / 2
        spots[(round(cx / 2), round(cy / 2), round(p[2] - p[0]), round(p[3] - p[1]))] = (cx, cy)
    cells = {}
    for (_, _, w, h), (cx, cy) in spots.items():
        cell = cells.setdefault((int(cx // 40), int(cy // 40)), [])
        if len(cell) < MAX_PER_CELL:
            cell.append((cx, cy, (w, h)))
    for kind in {m["k"] for m in marks if m["k"] != "КМ"}:
        group = [m for m in marks if m["k"] == kind]
        near = []
        for m in group:
            gx, gy = int(m["x"] // 40), int(m["y"] // 40)
            near.append([(d, cx, cy, size) for i in (gx - 1, gx, gx + 1) for j in (gy - 1, gy, gy + 1)
                         for cx, cy, size in cells.get((i, j), []) if (d := (cx - m["x"]) ** 2 + (cy - m["y"]) ** 2) < 900])
        votes = {}
        for found in near:
            for size in {f[3] for f in found}:
                votes[size] = votes.get(size, 0) + 1
        size = max(votes, key=lambda s: (votes[s], s[0] * s[1])) if votes else None
        if size is None or votes[size] < 0.8 * len(group):
            size = None
        pairs = sorted((f[0], n, f[1], f[2]) for n, found in enumerate(near) for f in found if f[3] == size)
        done, used = set(), set()
        for _, n, cx, cy in pairs:
            if n not in done and (cx, cy) not in used:
                done.add(n)
                used.add((cx, cy))
                group[n]["x"], group[n]["y"] = round(cx, 1), round(cy, 1)
        for n, m in enumerate(group):
            if n not in done:
                m["a"] = 1


def _diagram(text, boxes, runs, paths):
    """Структурная схема: «этаж — вид прибора — сколько штук»."""
    marks = [r for r in runs if r[4].upper().translate(_LOOK) in ("КМ", "КТ", "ВН")]
    if not marks or "шт" not in text:
        return []
    named = []
    for m in re.finditer(r"(\d{1,2}) ?- ?\n?[Ээ]таж", text):
        box = _span(boxes, *m.span())
        if box:
            named.append((box[1], int(m.group(1))))
    numbers = [(m.group(), _span(boxes, *m.span())) for m in re.finditer(r"\d+", text)]
    numbers = [(v, bx) for v, bx in numbers if bx]
    named.sort()
    out = []
    for r in marks:
        cy = (r[1] + r[3]) / 2
        under = [f for f in named if f[0] > cy]                 # подпись этажа стоит под своими приборами
        if not under:
            continue
        kind = r[4].upper().translate(_LOOK)
        near = sorted((bx[0], bx[2], v) for v, bx in numbers if 4 < (bx[1] + bx[3]) / 2 - cy < 16 and 8 < bx[0] - r[2] < 60)
        if not near:
            continue
        digits, end = "", None
        for x0, x1, v in near:                     # «1» и «1», записанные порознь, — это 11
            if end is not None and x0 - end > 1.6:
                break
            digits, end = digits + v, x1
        qty = int(digits[:4])
        sym = [p for p in paths if r[2] - 1 < p[0] < r[2] + 40 and abs((p[1] + p[3]) / 2 - cy) < 8 and p[3] - p[1] < 22]
        color = next((c for c in (_color(p[4]) for p in sym) if c), None)
        out.append({"floor": under[0][1], "k": kind, "qty": qty, "c": color, "parts": len(sym), "y": round(cy)})
    # на этаже две строки камер: у наружной значок с двойным корпусом (линий больше)
    for floor in {d["floor"] for d in out}:
        cams = [d for d in out if d["floor"] == floor and d["k"] == "ВН"]
        if len(cams) == 2 and cams[0]["parts"] != cams[1]["parts"]:
            max(cams, key=lambda d: d["parts"])["out"] = True
    for d in out:
        d.pop("parts")
        d.pop("y")
    return out


def read(data, only=None):
    """data — байты PDF; only — номера страниц (с 1). Возвращает {total, pages:[…]}."""
    doc = pdfium.PdfDocument(data)
    try:
        total = len(doc)
        pages, parts, start = [], {}, time.monotonic()
        for n in range(min(total, MAX_PAGES)):
            if only and n + 1 not in only:
                continue
            if time.monotonic() - start > MAX_SECONDS:
                return {"total": total, "pages": pages, "partial": True}
            page = doc[n]
            try:
                w, h = page.get_size()
                rot = page.get_rotation()
                uw, uh = (h, w) if rot in (90, 270) else (w, h)
                to = _display(rot, uw, uh)
                runs = _runs(page, to)
                text, boxes = _chars(page, to)
                if len(runs) < 4:
                    pages.append({"n": n + 1, "w": w, "h": h, "scan": True, "rows": [], "labels": [], "diagram": []})
                    continue
                ru = text.upper().translate(_LOOK)
                for m in PART.finditer(text):
                    parts[m.group(1)] = parts.get(m.group(1), 0) + 1
                want_table = re.search(r"(?i)наименование", text) and re.search(r"(?i)\bкол", text)
                want_marks = LABEL.search(ru) or SOUE.search(text) or FIRE.search(text)
                want_diag = "шт" in text and re.search(r"(?i)этаж", text)
                paths = _paths(page, to) if want_table or want_marks or want_diag else []
                title = re.search(r"(?i)план[ \n][^\n]{0,80}?(\d{1,2}) ?- ?го ?\n?этаж[^\n]{0,20}", text)
                pages.append({"n": n + 1, "w": round(w, 1), "h": round(h, 1),
                              "title": " ".join(title.group().split())[:120] if title else "",
                              "floor": int(title.group(1)) if title else None,
                              "kind": "works" if re.search(r"(?i)ведомость объ[её]м", text) else "spec" if re.search(r"(?i)спецификаци", text) else "",
                              "rows": _table(text, boxes, runs, *_rules(paths, to), works=bool(re.search(r"(?i)ведомость объ[её]м", text))) if want_table else [],
                              "labels": _labels(text, boxes, runs, paths) if want_marks else [],
                              "diagram": _diagram(text, boxes, runs, paths) if want_diag else []})
            finally:
                page.close()
        return {"total": total, "pages": pages, "partial": total > MAX_PAGES,
                "part": max(parts, key=parts.get) if parts else ""}
    finally:
        doc.close()


def _main():
    """Запуск сервером: PDF на входе, JSON на выходе; аргумент — номера страниц через запятую."""
    only = {int(n) for n in (sys.argv[1] if len(sys.argv) > 1 else "").split(",") if n}
    result = read(sys.stdin.buffer.read(), only or None)
    sys.stdout.buffer.write(json.dumps(result, allow_nan=False).encode("utf-8", "replace"))


if __name__ == "__main__":
    _main()
