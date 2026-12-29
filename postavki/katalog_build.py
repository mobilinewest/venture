# Учёт Mobiline West. © 2025–2026 ООО «Mobiline West». Все права защищены.
# Копирование, распространение и изменение без письменного разрешения правообладателя запрещены (LICENSE.txt).
"""Сборка каталога (katalog.js) из прайс-листов Excel с картинками.

Запуск:  python katalog_build.py прайс1.xlsx прайс2.xlsx ...
Нужно один раз:  pip install openpyxl pillow
Понимает три вида прайсов:
  * «Изображение | Наименование | Цена USD | Цена с НДС | Характеристика» (как у KSS),
  * «Наименование | Изображение | Описание | цена» (как у DARIAN),
  * прочие таблицы: ищет колонки «наименование», «артикул», «цена/опт», «UZS» или угадывает их.
Результат: katalog.js рядом с программой (старый файл заменяется).
"""
import openpyxl, re, io, json, sys, warnings, hashlib, base64, os, datetime
from PIL import Image, ImageChops
warnings.filterwarnings('ignore')
THUMB = 96

def num(v):
    if v is None: return None
    if isinstance(v, (int, float)): return float(v)
    s = str(v).strip().replace('\xa0', '').replace(' ', '')
    s = re.sub(r',(\d{2})$', r'.\1', s).replace(',', '.').rstrip('.')
    try: return float(s)
    except ValueError: return None

def txt(v): return re.sub(r'[ \t]+', ' ', str(v)).strip() if v is not None else ''

class Cat:
    def __init__(self):
        self.items, self.imgs, self.imgidx = [], [], {}
    def img(self, data):
        h = hashlib.md5(data).hexdigest()
        if h in self.imgidx: return self.imgidx[h]
        try:
            im = Image.open(io.BytesIO(data)); im.load()
            if im.mode in ('RGBA', 'LA', 'P'):
                im = im.convert('RGBA'); bg = Image.new('RGB', im.size, 'white'); bg.paste(im, mask=im.split()[3]); im = bg
            else: im = im.convert('RGB')
            bb = ImageChops.difference(im, Image.new('RGB', im.size, 'white')).convert('L').point(lambda p: 255 if p > 12 else 0).getbbox()
            if bb: im = im.crop(bb)
            im.thumbnail((THUMB, THUMB), Image.LANCZOS)
            b = io.BytesIO(); im.save(b, 'JPEG', quality=70, optimize=True)
            self.imgs.append('data:image/jpeg;base64,' + base64.b64encode(b.getvalue()).decode())
        except Exception:
            return None
        self.imgidx[h] = len(self.imgs) - 1
        return self.imgidx[h]
    def add(self, src, cat, name, usd=None, uzs=None, desc='', sku='', img=None, note='', brand_prefix=False):
        name = txt(name)
        if '\n' in name:
            first, rest = name.split('\n', 1)
            if len(first.strip()) >= 3: name = first.strip(); desc = (rest.replace('\n', ' ') + ' ' + txt(desc)).strip()
            else: name = name.replace('\n', ' ')
        if not name or len(name) < 2: return
        d = txt(desc)
        if len(name) > 150:
            cut = name.rfind(',', 0, 150); cut = cut if cut > 60 else 150
            d = (name[cut:].lstrip(', ') + ' ' + d).strip(); name = name[:cut]
        if brand_prefix and len(name) < 28:
            br = cat.split(' / ')[0].strip()
            if br and ',' not in br and br.split()[0].lower() not in name.lower() and not re.search('[а-я]', br.lower()): name = br + ' ' + name
        if d == name: d = ''
        self.items.append(dict(s=src, c=txt(cat), n=name, u=usd, z=uzs, d=d[:400], k=txt(sku), i=img, o=txt(note)))

def rowimgs(ws, col):
    m = {}
    for im in ws._images:
        try: r = im.anchor._from.row + 1; c = im.anchor._from.col
        except Exception: continue
        if c == col and r not in m:
            try: m[r] = im._data()
            except Exception: pass
    return m

def sheet_kind(ws):
    for r in ws.iter_rows(min_row=1, max_row=4, values_only=True):
        low = [txt(x).lower() for x in r[:6]]
        if len(low) >= 3 and low[0] == 'изображение' and low[1] == 'наименование': return 'img_first'
        if len(low) >= 3 and low[0] == 'наименование' and low[1] == 'изображение': return 'name_first'
    return 'generic'

def parse_img_first(C, src, ws, seen):
    im = rowimgs(ws, 0); sec = ws.title.strip()
    for r in ws.iter_rows(min_row=2):
        a, b, c, d, e = ([x.value for x in r] + [None] * 5)[:5]
        if b is None and a is not None and num(a) is None: sec = ws.title.strip() + ' / ' + txt(a); continue
        if b is None or txt(b) == 'Наименование': continue
        C.add(src, sec, b, num(c), num(d), e, img=C.img(im[r[0].row]) if r[0].row in im else None); seen.add(txt(b).lower())

def parse_name_first(C, src, ws):
    im = rowimgs(ws, 1)
    for r in ws.iter_rows(min_row=3):
        a, b, c, d = ([x.value for x in r] + [None] * 4)[:4]
        if not a: continue
        p = num(d)
        C.add(src, src + ' / ' + ws.title, a, round(p, 2) if p is not None else None, None, c,
              img=C.img(im[r[0].row]) if r[0].row in im else None, note='' if p is not None else txt(d))

def parse_generic(C, src, ws):
    rows = [[c.value for c in r] for r in ws.iter_rows()]
    hdr = None
    for i, r in enumerate(rows[:8]):
        low = [txt(x).lower() for x in r]
        if any(('наимен' in x or x == 'номенклатура') for x in low): hdr = (i, low); break
    namec = descc = skuc = catc = uzsc = None; pricec = []
    if hdr:
        for j, x in enumerate(hdr[1]):
            if x in ('наименование', 'номенклатура') and namec is None: namec = j
            elif 'характ' in x or 'описан' in x: descc = j
            elif 'артикул' in x: skuc = j
            elif 'вид номенклатуры' in x: catc = j
            elif 'uzs' in x or 'сум' in x: uzsc = j if (uzsc is None or 'с ндс' in x) else uzsc
            elif any(k in x for k in ('опт', 'цена', 'usd', '$', 'розница')): pricec.append((0 if ('опт' in x or '$' in x or 'usd' in x) else 1, j))
        pricec = [j for _, j in sorted(pricec)]
    sec = ws.title
    for r in rows[(hdr[0] + 1) if hdr else 0:]:
        cells = [(j, v) for j, v in enumerate(r) if v is not None and txt(v) != '']
        if not cells: continue
        texts = [(j, txt(v)) for j, v in cells if num(v) is None]
        nums = [(j, num(v)) for j, v in cells if num(v) is not None]
        if not nums and texts:
            lt = max((t for j, t in texts), key=len)
            if len(lt) < 45 and not re.search(r'\d{2,}', lt) and lt.lower() not in ('опт', 'розница', 'цена'):
                h = [t for j, t in texts if t.lower() not in ('опт', 'розница', 'цена', 'цена опт', 'цена розница')]
                if h: sec = ws.title + ' / ' + h[0].split('\n')[0]
                continue
        g = lambda c: r[c] if c is not None and c < len(r) else None
        if hdr and namec is not None:
            if not txt(g(namec)): continue
            usd = next((num(g(j)) for j in pricec if num(g(j)) is not None), None)
            uzs = num(g(uzsc))
            if usd is not None and usd > 20000 and uzs is None: uzs, usd = usd, None
            cat = txt(g(catc))
            C.add(src, (ws.title + ' / ' + cat) if cat else sec, g(namec), usd, uzs, txt(g(descc)), txt(g(skuc)), brand_prefix=True)
        else:
            cand = [(j, t) for j, t in texts if j <= 4 and not t.lower().endswith('штук') and t.lower() not in ('опт', 'розница', 'цена')]
            if not cand: continue
            name = max(cand, key=lambda x: len(x[1]) if len(x[1]) < 600 else 0)
            sku = next((t for j, t in cand if j != name[0] and re.fullmatch(r'[A-Z0-9][A-Za-z0-9\-\./_]{4,}', t)), '')
            pr = [v for j, v in nums if j > name[0] and 0 < v < 100000]
            C.add(src, sec, name[1], pr[0] if pr else None, None, ' '.join(t for j, t in texts if j > 4)[:400], sku, brand_prefix=True)

def source_name(path):
    b = os.path.basename(path)
    b = re.sub(r'^[0-9a-f]{8}-', '', b)       # служебный префикс загрузки
    b = re.sub(r'\.xlsx?$', '', b, flags=re.I)
    for k, v in (('kss', 'KSS'), ('kamol', 'KSS'), ('darianlaptop', 'DARIAN Laptop'), ('darian', 'DARIAN'), ('prosonic', 'Prosonic'), ('agecomputer', 'Age Computers'), ('age', 'Age Computers')):
        if k in b.lower(): return v
    b = re.sub(r'\d{1,2}[._-]\d{1,2}[._-]\d{2,4}|\(\d+\)', ' ', b)     # дата в названии не делает прайс другим поставщиком
    b = re.sub(r'\s+', ' ', b)
    return re.sub(r'[_]+', ' ', b).strip()[:30] or 'Прайс'

def count(data, name):
    """Сколько позиций даст этот прайс — проверяется до того, как он попадёт в папку."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        p = os.path.join(tmp, re.sub(r'[\\/]', ' ', name) if name.lower().endswith('.xlsx') else 'p.xlsx')
        with open(p, 'wb') as f: f.write(data)
        out = os.path.join(tmp, 'k.js')
        build([p], out)
        return len(read_out(out)['items'])

def read_out(path):
    try:
        s = open(path, encoding='utf-8').read()
        return json.loads(s[s.index('window.KATALOG=') + 15:].strip().rstrip(';'))
    except (OSError, ValueError):
        return None

def keep_old(data, old, drop=()):
    """Поставщики, чьих файлов сейчас нет в папке, остаются в каталоге со своими фото."""
    if not old: return 0
    cats = {c: i for i, c in enumerate(data['cats'])}
    imgs, n = {}, 0
    for r in old.get('items', []):
        if r[0] in data['src'] or r[0] in drop: continue
        c = old['cats'][r[1]]
        if c not in cats: cats[c] = len(data['cats']); data['cats'].append(c)
        i = r[7]
        if i is not None:
            if i not in imgs: imgs[i] = len(data['imgs']); data['imgs'].append(old['imgs'][i])
            i = imgs[i]
        data['items'].append([r[0], cats[c], r[2], r[3], r[4], r[5], r[6], i, r[8]]); n += 1
    for k, v in old.get('src', {}).items():
        if k not in drop: data['src'].setdefault(k, v)
    return n

def add_snapshot(C, path):
    """Каталог магазина, скачанный kss_prices.py: цены в сумах, фото рядом в папке img."""
    with open(path, encoding='utf-8') as f: items = json.load(f)['items']
    pics = os.path.join(os.path.dirname(path), 'img')
    for x in items:
        img = None
        if re.fullmatch(r'[0-9a-f]{24}\.jpg', x.get('pic') or ''):
            try:
                with open(os.path.join(pics, x['pic']), 'rb') as f: img = C.img(f.read())
            except OSError: pass
        C.add('KSS.uz', 'KSS.uz / ' + x['cat'], x['name'], None, x['price'], x['desc'], x['model'], img=img)
    return len(items)

def build(paths, out, keep=(), drop=(), snapshot=None):
    """keep — прежние каталоги: поставщики, которых нет в файлах, берутся из них; drop — убранные поставщики."""
    C = Cat(); srcs = {}; rate = None
    for p in paths:
        src = source_name(p); wb = openpyxl.load_workbook(p, data_only=True); n0 = len(C.items); seen = set(); short = None
        for ws in wb.worksheets:
            t = ws.title.strip().lower()
            if t in ('export',): continue                      # дубль остальных листов
            if t == 'короткий прайс': short = ws; continue      # берём только то, чего нет на других листах
            if t == 'без скидок':                               # отдельный лист без картинок
                for r in ws.iter_rows(min_row=4, values_only=True):
                    if len(r) > 2 and r[1] and num(r[2]) is not None: C.add(src, 'Без скидок — ' + txt(ws.cell(1, 1).value).replace('БЕЗ СКИДОК — ', ''), r[1], num(r[2]), num(r[3]), note='без скидок')
                continue
            k = sheet_kind(ws)
            if k == 'img_first':
                parse_img_first(C, src, ws, seen)
                if rate is None and num(ws.cell(1, 8).value): rate = num(ws.cell(1, 8).value)
            elif k == 'name_first': parse_name_first(C, src, ws)
            else: parse_generic(C, src, ws)
        if short is not None:
            for r in short.iter_rows(min_row=2, values_only=True):
                if r and r[0] and txt(r[0]).lower() not in seen and len(r) > 1 and num(r[1]) is not None:
                    C.add(src, 'Короткий прайс (без фото)', r[0], num(r[1]), None, note=('в коробке: ' + txt(r[2])) if len(r) > 2 and r[2] else '')
        srcs[src] = {'n': src, 'cnt': len(C.items) - n0, 'file': re.sub(r'^[0-9a-f]{8}-', '', os.path.basename(p))}
        print(f'{src}: {len(C.items) - n0} позиций')
    if snapshot:
        n = add_snapshot(C, snapshot)
        srcs['KSS.uz'] = {'n': 'KSS.uz', 'cnt': n, 'file': 'сайт kss.uz'}
        print(f'KSS.uz: {n} позиций')
    cats = []; ci = {}
    rows = []
    for x in C.items:
        if x['c'] not in ci: ci[x['c']] = len(cats); cats.append(x['c'])
        rows.append([x['s'], ci[x['c']], x['n'], x['u'], x['z'], x['d'], x['k'], x['i'], x['o']])
    data = {'date': datetime.date.today().strftime('%d.%m.%Y'), 'rate': rate or 12500, 'src': srcs, 'cats': cats, 'items': rows, 'imgs': C.imgs}
    olds = [p for p in keep if os.path.exists(p)]
    loaded = [read_out(p) for p in olds]
    if olds and not any(loaded):
        raise ValueError('прежний каталог не читается — не пересобран, чтобы не потерять поставщиков')
    kept = 0
    for old in loaded:
        if not old: continue
        if rate is None: rate = data['rate'] = old.get('rate') or data['rate']
        kept += keep_old(data, old, drop)
    if olds: print('Оставлено от прежнего каталога:', kept)
    data['items'].sort(key=lambda r: r[0] == 'KSS.uz')     # при одинаковом названии берётся цена поставщика, а не сайта
    tmp = f'{out}.{os.getpid()}.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write('/* Каталог товаров: собран katalog_build.py. Учёт Mobiline West © ООО «Mobiline West» */\nwindow.KATALOG=' + json.dumps(data, ensure_ascii=False, separators=(',', ':')) + ';\n')
    os.replace(tmp, out)
    print(f'Готово: {len(data["items"])} позиций, {len(C.imgs)} фото → {out} ({os.path.getsize(out) // 1024} КБ)')

if __name__ == '__main__':
    if len(sys.argv) < 2: print(__doc__); sys.exit(1)
    build(sys.argv[1:], os.path.join(os.path.dirname(os.path.abspath(__file__)), 'katalog.js'))
