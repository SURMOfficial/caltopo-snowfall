import sys,json,urllib.request as u
from concurrent.futures import ThreadPoolExecutor
B='https://wcc.sc.egov.usda.gov/awdbRestApi/services/v1/'
def g(x):
    for k in range(4):
        try:return json.loads(u.urlopen(B+x,timeout=60).read())
        except Exception as e: err=e
    raise err
st=g('stations?stationTriplets=*:*:SNTL&elements=WTEQ&activeOnly=true');ids=[s['stationTriplet'] for s in st]
J=[(ids[i:i+60],a,b) for i in range(0,len(ids),60) for a,b in(('2025-11-20','2026-04-12'),('2026-11-19','2026-12-18'))]
def one(j):
    r=g(f"data?stationTriplets={','.join(j[0])}&elements=WTEQ&duration=DAILY&beginDate={j[1]}&endDate={j[2]}")
    return [(s['stationTriplet'],v['date'],v['value']) for s in r for e in s['data'] for v in e['values'] if v.get('value') is not None]
with ThreadPoolExecutor(4) as p: rows=[r for x in p.map(one,J) for r in x]
json.dump({'st':[(s['stationTriplet'],s['latitude'],s['longitude'],s['elevation']*.3048) for s in st],'rows':rows},open(sys.argv[1]+'/snotel.json','w'))
print('snotel',len(st),'stations',len(rows),'values')
