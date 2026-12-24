"""Добавляет перечень нормативных документов (tools/normdocs.txt) в normy.js как window.NORMDOCS.
Формат файла: строка «#Группа», затем «шифр|наименование». Запуск: python3 tools/add_docs.py normy.js"""
import json, re, sys, os
here = os.path.dirname(os.path.abspath(__file__))
grp, out = '', []
for line in open(os.path.join(here, 'normdocs.txt'), encoding='utf-8'):
    line = line.strip()
    if not line: continue
    if line.startswith('#'): grp = line[1:].strip(); continue
    code, title = (line.split('|', 1) + [''])[:2]
    out.append([grp, code.strip(), title.strip()])
p = sys.argv[1]; s = open(p, encoding='utf-8').read()
s = re.sub(r'\nwindow\.NORMDOCS=.*', '', s, flags=re.S).rstrip('\n') + '\n'
s += 'window.NORMDOCS=' + json.dumps(out, ensure_ascii=False, separators=(',', ':')) + ';\n'
open(p, 'w', encoding='utf-8').write(s); print(len(out), 'documents')
