import json,urllib.request as u,collections,sys
n=collections.Counter()
for y in(2025,2026):
    for l in open(f'ghcn{y}.csv'): n[l.split(',',1)[0]]+=1
o=[]
for l in u.urlopen('https://noaa-ghcn-pds.s3.amazonaws.com/ghcnd-stations.txt',timeout=60).read().decode().splitlines():
    i=l[:11]
    if n[i]>=15:
        a,b,e=float(l[12:20]),float(l[21:30]),float(l[31:37])
        if 25<a<56 and -135<b<-59.5: o.append((i,a,b,e))
g=len(o)
for s,a,b,e in json.load(open('snotel.json'))['st']:
    if 25<a<56: o.append((s,a,b,round(e,1)))
open(sys.argv[1],'w').write(''.join(f'{i},{a},{b},{e}\n' for i,a,b,e in o));print(g,'GHCN',len(o)-g,'SNOTEL')
