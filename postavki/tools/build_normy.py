import json, re, sys
raw=json.load(open('norms_raw.json',encoding='utf-8')); pr=json.load(open('prices.json',encoding='utf-8'))
K={'Затраты труда рабочих':'L','Затраты труда машинистов':'LM','Машины и механизмы':'M','Материалы':'T','Оборудование':'E'}
norm=lambda s: re.sub(r'[^a-zа-я0-9]+',' ',s.lower().replace('ё','е')).strip()
pn={norm(k):v for k,v in pr.items()}
res={'L':['Затраты труда рабочих-монтажников','чел.-ч','L'],'LM':['Затраты труда машинистов','чел.-ч','LM']}; N={}; price={}
def cc(c):
    m=re.match(r'^(\d{2})-(\d{2})-(\d{1,3})-(\d{1,2})$',c)
    return f"{m.group(1)}-{m.group(2)}-{m.group(3).zfill(3)}-{m.group(4).zfill(2)}" if m else c
for n in raw['norms']:
    n['code']=cc(n['code'])
    if n['code'] in N: continue
    rr=[]
    for k,c,nm,u,q in n['res']:
        kk=K.get(k,'T'); rc='L' if kk=='L' else 'LM' if kk=='LM' else (c if c not in ('—','') else 'X'+str(abs(hash(nm))%10**6))
        if kk=='E' and rc=='С9': rc='E9'
        if rc not in res: res[rc]=[nm,u,kk]
        if kk in('M','T') and rc not in price:
            p=pn.get(norm(nm))
            if p and p[1].replace(' ','').lower()==u.replace(' ','').lower(): price[rc]=[round(p[0],2),'ориентир smeta.yechim.co.uz ('+p[3][:40]+')',p[2]]
        rr.append([rc,q])
    N[n['code']]=[n['name'],n['unit'],rr,n['tab']]
out={'date':'2026-12','src':'ШНК 4.17 (сборник 10 «Оборудование связи», часть сборников 08 и 11), РСНп сборник 2 — по открытому справочнику smeta.yechim.co.uz','n':N,'res':res,'price':price}
js='/* База нормативов РУз для смет: собрана build_normy.py. Не редактируйте вручную */\nwindow.NORMY='+json.dumps(out,ensure_ascii=False,separators=(',',':'))+';\n'
open(sys.argv[1],'w',encoding='utf-8').write(js)
print(len(N),'norms',len(res),'res',len(price),'priced', len(js)//1024,'KB')
