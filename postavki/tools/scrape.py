import re, html, json, time, sys, os, urllib.request
B='https://smeta.yechim.co.uz'; OUT=sys.argv[1]; os.makedirs(OUT+'/pages',exist_ok=True)
def get(path):
    fn=OUT+'/pages/'+path.strip('/').replace('/','_')+'.html'
    if os.path.exists(fn): return open(fn,encoding='utf-8').read()
    for a in range(3):
        try:
            r=urllib.request.urlopen(urllib.request.Request(B+path,headers={'User-Agent':'Mozilla/5.0 (smeta norms reader)'}),timeout=60); s=r.read().decode('utf-8','ignore'); open(fn,'w',encoding='utf-8').write(s); time.sleep(1.0); return s
        except Exception as e: print('retry',path,e,flush=True); time.sleep(5)
    return ''
def tables(coll, sb):
    s=get(f'/catalog/{coll}/{sb}'); return sorted(set(re.findall(rf'href="(/catalog/{coll}/{sb}/\d+/\d+)"',s))), s
cl=lambda x: html.unescape(re.sub(r'<[^>]+>','',x)).strip()
norms=[]; tabt={}
def parse(path):
    s=get(path)
    t=re.search(r'<h1[^>]*>(.*?)</h1>',s,re.S); tt=cl(t.group(1)) if t else ''
    for m in re.finditer(r'<article class="card"><div class="tariff-label"><a[^>]*>([\d-]+)</a><span[^>]*>(.*?)</span></div><h3>(.*?)</h3>(.*?)</article>',s,re.S):
        code,unit,name,body=m.group(1),cl(m.group(2)),cl(m.group(3)),m.group(4); res=[]
        for r in re.finditer(r'<tr><td>(.*?)</td><td>(.*?)</td><td>(.*?)</td><td>(.*?)</td><td>(.*?)</td></tr>',body,re.S):
            k,c,n,u,q=[cl(x) for x in r.groups()]
            try: q=float(q.replace('\xa0','').replace(' ','').replace(',','.'))
            except: continue
            res.append([k,c,n,u,q])
        norms.append({'code':code,'unit':unit,'name':name,'res':res,'tab':path})
    return tt
paths=[]
L,_=tables('shnk-4-17','10'); paths+=L
L8,s8=tables('shnk-4-17','08'); 
keep8=[p for p in L8 if re.search(r'/08/(01/(081|121)|02/(39\d|40\d|41\d)|03/(59\d|60\d))$',p)]; paths+=keep8
L11,_=tables('shnk-4-17','11'); paths+=[p for p in L11 if re.search(r'/11/(03/001|04/008)$',p)]
Lp,_=tables('rsnp-pnr','02'); paths+=Lp
print('tables',len(paths),flush=True)
for i,p in enumerate(paths):
    tabt[p]=parse(p)
    if i%20==0: print(i,p,len(norms),flush=True)
json.dump({'norms':norms,'tabs':tabt},open(OUT+'/norms_raw.json','w',encoding='utf-8'),ensure_ascii=False)
print('done',len(norms))
