# GHCN daily new snow: python obs.py YEAR OUT
import sys,gzip,urllib.request as u,io,csv
y,out=sys.argv[1:];lo,hi=('20251115','20260430') if y in('2025',) else ('20260101','20261231')
keep=0
with u.urlopen(f'https://noaa-ghcn-pds.s3.amazonaws.com/csv.gz/by_year/{y}.csv.gz',timeout=60) as r, gzip.open(r,'rt') as f, open(f'{out}/ghcn{y}.csv','w') as o:
    for l in f:
        if ',SNOW,' not in l or l[:2] not in('US','CA'): continue
        p=l.rstrip('\n').split(',')
        if p[2]!='SNOW' or p[5] or not('20251121'<=p[1]<='20260415' or p[1]>='20261120'): continue
        t=p[7] if len(p)>7 else ''
        if (t and 500<=int(t)<=1000) or (not t and p[0][:3] in('US1','CA1')): o.write(f'{p[0]},{p[1]},{p[3]}\n');keep+=1
print(y,'rows',keep)
