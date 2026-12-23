import re, html, json, time, sys, urllib.request
B='https://smeta.yechim.co.uz'; out={}
cl=lambda x: re.sub(r'\s+',' ',html.unescape(re.sub(r'<[^>]+>',' ',x))).strip()
for sec,pages in (('machines',8),('materials',2)):
    for pg in range(1,pages+1):
        u=f'{B}/price-catalog/{sec}?page={pg}'
        try: s=urllib.request.urlopen(urllib.request.Request(u,headers={'User-Agent':'Mozilla/5.0 (smeta norms reader)'}),timeout=60).read().decode('utf-8','ignore')
        except Exception as e: print('err',u,e); continue
        n=0
        for tr in re.findall(r'<tr>(.*?)</tr>',s,re.S):
            td=[cl(x) for x in re.findall(r'<td[^>]*>(.*?)</td>',tr,re.S)]
            if len(td)>=5 and re.search(r'\d',td[2]):
                try: p=float(td[2].replace(' ','').replace('\xa0','').replace(',','.'))
                except: continue
                out[td[0]]=[p,td[1],td[3],td[4][:80],sec]; n+=1
        print(sec,pg,n,flush=True); time.sleep(1.5)
json.dump(out,open('prices.json','w',encoding='utf-8'),ensure_ascii=False); print(len(out))
