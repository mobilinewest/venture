#!/usr/bin/env python3
"""Сборка: python3 build.py <world-atlas/countries-50m.json> <cities.json> → Rodoslovnaya.html (один файл, без интернета)."""
import json, sys, pathlib
here = pathlib.Path(__file__).parent
topo = json.load(open(sys.argv[1])); cities = json.load(open(sys.argv[2]))
sc, tr = topo['transform']['scale'], topo['transform']['translate']
arcs = []
for a in topo['arcs']:
    x = y = 0; pts = []
    for dx, dy in a:
        x += dx; y += dy; pts.append((x*sc[0]+tr[0], -(y*sc[1]+tr[1])))
    arcs.append(pts)
def ring(ids):
    out = []
    for i in ids:
        p = arcs[i] if i >= 0 else arcs[~i][::-1]
        out += p if not out else p[1:]
    d, last = '', None
    for x, y in out:
        k = (round(x, 2), round(y, 2))
        if k == last: continue
        if last and abs(k[0]-last[0]) > 180: d += f'M{k[0]} {k[1]}'
        else: d += ('L' if d else 'M') + f'{k[0]} {k[1]}'
        last = k
    return d + 'Z'
paths = []
for g in topo['objects']['countries']['geometries']:
    polys = g['arcs'] if g['type'] == 'MultiPolygon' else [g['arcs']]
    paths.append(''.join(ring(r) for p in polys for r in p))
keep = {'UZ','KZ','KG','TJ','TM','AF','RU','UA','BY','AZ','AM','GE','TR','IR','SA','CN','IN','PK','DE','KR','AE','US','IL','PL','LV','LT','EE','MD'}
cc = [[c['name'], c['country'], round(float(c['lat']), 3), round(float(c['lng']), 3)] for c in cities if c['country'] in keep]
html = (here/'src.html').read_text(encoding='utf-8')
html = html.replace('/*MAP*/[]', json.dumps(paths, separators=(',', ':'))).replace('/*CITIES*/[]', json.dumps(cc, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/'))
(here/'Rodoslovnaya.html').write_text(html, encoding='utf-8')
print('countries', len(paths), 'cities', len(cc), 'size', (here/'Rodoslovnaya.html').stat().st_size)
