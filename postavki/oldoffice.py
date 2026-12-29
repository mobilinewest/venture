# Учёт Mobiline West. © 2025–2026 ООО «Mobiline West». Все права защищены.
# Копирование, распространение и изменение без письменного разрешения правообладателя запрещены (LICENSE.txt).
"""Старые форматы Office: .xls (BIFF, через xlrd) и .doc (Word 97–2003).

Читает только значения и текст. Макросы, формулы и вложения не выполняются и не открываются.
"""
import io
import os
import struct

import xlrd
from xlrd import compdoc

OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
MAX_SHEETS = 60
MAX_ROWS = 20_000           # на лист
MAX_COLS = 60
MAX_CELLS = 600_000         # на файл
MAX_TEXT = 1_500_000
MAX_CHARS = 8_000_000       # весь текст .xls: одна длинная строка может повторяться в тысячах ячеек


def _value(book, cell):
    v = cell.value
    if cell.ctype == xlrd.XL_CELL_NUMBER:
        return str(int(v)) if v == int(v) and abs(v) < 1e15 else repr(round(v, 9))
    if cell.ctype == xlrd.XL_CELL_DATE:
        try:
            y, m, d = xlrd.xldate_as_tuple(v, book.datemode)[:3]
            return f"{d:02d}.{m:02d}.{y}" if y else str(v)
        except (ValueError, OverflowError, xlrd.XLDateError):
            return str(v)
    if cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK, xlrd.XL_CELL_ERROR):
        return ""
    if cell.ctype == xlrd.XL_CELL_BOOLEAN:
        return "1" if v else "0"
    return str(v)[:2000]


def xls_sheets(data, typed=False):
    """Все листы книги: [{"name", "rows"}]. Обрезанное называется в "cut" — молча ничего не теряется."""
    with open(os.devnull, "w", encoding="utf-8") as quiet:
        book = xlrd.open_workbook(file_contents=data, logfile=quiet, on_demand=True, ragged_rows=True)
        sheets, cut, cells, chars = [], [], 0, 0
        for i, name in enumerate(book.sheet_names()):
            if i >= MAX_SHEETS or cells >= MAX_CELLS or chars >= MAX_CHARS:
                cut.append(f"лист «{name}» не прочитан")
                continue
            sh = book.sheet_by_index(i)
            if sh.nrows > MAX_ROWS or sh.ncols > MAX_COLS:
                cut.append(f"лист «{name}» прочитан не полностью")
            rows = []
            for r in range(min(sh.nrows, MAX_ROWS)):
                row = []
                for c in range(min(MAX_COLS, sh.row_len(r))):
                    cell = sh.cell(r, c)
                    v = _value(book, cell)
                    chars += len(v)
                    if typed and cell.ctype == xlrd.XL_CELL_NUMBER:          # в прайсе число остаётся числом, текст «00123» — текстом
                        v = int(cell.value) if cell.value == int(cell.value) and abs(cell.value) < 1e15 else cell.value
                    row.append(v)
                    if chars >= MAX_CHARS:
                        break
                rows.append(row)
                cells += len(row) + 1
                if cells >= MAX_CELLS or chars >= MAX_CHARS:
                    cut.append(f"лист «{name}» прочитан не полностью")
                    break
            sheets.append({"name": name, "rows": rows})
            book.unload_sheet(i)
    return {"sheets": sheets, "cut": cut}


def _doc_text(data):
    """Основной текст .doc по таблице кусков (MS-DOC): ячейки таблиц кончаются знаком \\x07."""
    with open(os.devnull, "w", encoding="utf-8") as quiet:
        cd = compdoc.CompDoc(data, logfile=quiet)
        word = cd.get_named_stream("WordDocument")
        if not word or len(word) < 0x1AA:
            raise ValueError("это не документ Word")
        flags = struct.unpack_from("<H", word, 0x0A)[0]
        if flags & 0x0100:
            raise ValueError("документ защищён паролем")
        table = cd.get_named_stream("1Table" if flags & 0x0200 else "0Table")
    chars = struct.unpack_from("<i", word, 0x4C)[0]
    fc_clx, lcb_clx = struct.unpack_from("<II", word, 0x1A2)
    clx = (table or b"")[fc_clx:fc_clx + lcb_clx]
    at = 0
    while at + 3 <= len(clx) and clx[at] == 1:                 # свойства — пропускаются
        at += 3 + struct.unpack_from("<H", clx, at + 1)[0]
    if at + 5 > len(clx) or clx[at] != 2:
        raise ValueError("текст документа не читается — откройте в Word и сохраните как .docx")
    size = struct.unpack_from("<I", clx, at + 1)[0]
    plc = clx[at + 5:at + 5 + size]
    n = (len(plc) - 4) // 12
    cps = struct.unpack_from(f"<{n + 1}i", plc, 0)
    out, total = [], 0
    for i in range(n):
        fc = struct.unpack_from("<I", plc, 4 * (n + 1) + 8 * i + 2)[0]
        count = min(cps[i + 1], chars) - cps[i]
        if count <= 0:
            continue
        count = min(count, MAX_TEXT - total)
        if count <= 0:
            break
        if fc & 0x40000000:
            start = (fc & 0x3FFFFFFF) // 2
            out.append(word[start:start + count].decode("cp1252", "replace"))
        else:
            out.append(word[fc:fc + 2 * count].decode("utf-16-le", "replace"))
        total += count
    return "".join(out)


def _table_rows(cells):
    """Ячейки таблицы подряд → строки. После каждой строки Word ставит пустой знак конца строки."""
    for width in range(1, 41):
        step = width + 1
        if len(cells) % step == 0 and all(cells[i] == "" for i in range(width, len(cells), step)):
            return [cells[i:i + width] for i in range(0, len(cells), step)]
    rows, row = [], []                                          # строки разной ширины (объединённые ячейки)
    for c in cells:
        if c == "" and row:
            rows.append(row)
            row = []
        else:
            row.append(c)
    return rows + ([row] if row else [])


def doc_tables(data):
    text = _doc_text(data)
    parts = text.split("\x07")
    tables, lines, cells = [], [], []

    def flush():
        if cells:
            tables.append(_table_rows(cells[:]))
            lines.extend("\t".join(r) for r in tables[-1])
            cells.clear()

    for i, part in enumerate(parts):
        last = i == len(parts) - 1
        before = part.split("\r")
        # абзацы перед таблицей — это уже не ячейка
        if not last and len(before) > 1 and (not cells or len(before) > 3):
            flush()
            lines.extend(before[:-1])
            part = before[-1]
        if last:
            flush()
            lines.extend(before)
            break
        cells.append(" ".join(x.strip() for x in part.replace("\x0b", " ").split("\r")).strip())
    clean = "\n".join(lines)
    clean = "".join(ch for ch in clean if ch in "\n\t" or ord(ch) >= 32)
    return {"text": clean, "tables": tables}


def read(data):
    """По содержимому, а не по расширению: «.xls» бывает и новой книгой, и веб-страницей."""
    if data[:2] == b"PK":
        return {"zip": True}
    if data[:8] != OLE:
        head = data[:600].lstrip().lower()
        if head.startswith((b"<", b"\xef\xbb\xbf<")):
            return {"html": True}
        raise ValueError("это не файл Excel или Word старого формата")
    with open(os.devnull, "w", encoding="utf-8") as quiet:
        cd = compdoc.CompDoc(data, logfile=quiet)
        is_word = cd.locate_named_stream("WordDocument")[0] is not None
    return doc_tables(data) if is_word else xls_sheets(data)


def xls_to_xlsx(data):
    """Старый прайс .xls → (.xlsx, что не поместилось). Картинки из .xls не переносятся."""
    import openpyxl
    res = xls_sheets(data, typed=True)
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for s in res["sheets"]:
        ws = wb.create_sheet(str(s["name"])[:31] or "Лист")
        for r, row in enumerate(s["rows"], 1):               # свой счётчик строк: ws.max_row обходит весь лист
            for c, v in enumerate(row, 1):
                if v == "":
                    continue
                if isinstance(v, str):
                    cell = ws.cell(r, c, "".join(ch for ch in v if ch in "\n\t" or ord(ch) >= 32))
                    cell.data_type = "s"                     # «=…» из чужого файла остаётся текстом, а не формулой
                else:
                    ws.cell(r, c, v)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue(), res["cut"]
