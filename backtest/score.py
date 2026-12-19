"""Score each method against measured snow. No method has anything fitted to these storms."""
import csv,json,glob,os,pickle,sys,warnings;warnings.filterwarnings('ignore')
from datetime import datetime,timedelta
import numpy as np
from affine import Affine
from rasterio.warp import reproject,Resampling,transform
S=os.path.dirname(os.path.abspath(__file__));_,_,crs,tr=pickle.load(open(S+'/../all.pkl','rb'))
rows=list(csv.reader(open(S+'/stations.csv')));ID=[r[0] for r in rows];LAT,LON,EL=(np.array([float(r[i]) for r in rows]) for i in(1,2,3))
N=len(ID);pos={s:i for i,s in enumerate(ID)};sno=np.array([s.endswith('SNTL') for s in ID])
clim=sum(np.load(f'{S}/st_{m}.npy') for m in('12','01','02'))/3;dem=np.maximum(np.load(S+'/st_dem.npy'),0)
xs,ys=transform('EPSG:4326',crs,LON.tolist(),LAT.tolist());C=((np.array(xs)-tr.c)/tr.a).astype(int).clip(0,2344);R=((np.array(ys)-tr.f)/tr.e).astype(int).clip(0,1596)
def smooth(a,step):
    """What a model with this grid sees: average onto its grid, then back, bilinear."""
    w,h=round(95/step),round(47/step);g=np.zeros((h,w),'float32');gt=Affine(step,0,-145-step/2,0,-step,62+step/2);o=np.zeros(a.shape,'float32')
    reproject(a,g,src_transform=tr,src_crs=crs,dst_transform=gt,dst_crs='EPSG:4326',resampling=Resampling.average,src_nodata=np.nan,dst_nodata=np.nan)
    reproject(g,o,src_transform=gt,src_crs='EPSG:4326',dst_transform=tr,dst_crs=crs,resampling=Resampling.bilinear,src_nodata=np.nan,dst_nodata=np.nan);return o
T={}
for st in(.1,.15,.25):
    f=np.clip(clim/smooth(clim,st),.4,2.5);T[st]=(np.nan_to_num(f,nan=1)[R,C],np.nan_to_num(dem-smooth(dem,st))[R,C])
print('wet-slope factor at SNOTEL, 25km grid, percentiles',np.percentile(T[.25][0][sno],[5,50,95]).round(2),' gridded height minus station m',np.percentile((dem[R,C]-EL)[sno],[5,50,95]).round())
obs={}
for y in(2025,2026):
    for l in open(f'{S}/ghcn{y}.csv'):
        i,d,v=l.split(',')
        if i in pos: obs.setdefault(d,np.full(N,np.nan,'float32'))[pos[i]]=float(v)/25.4
J=json.load(open(S+'/snotel.json'));swe={}
for i,d,v in J['rows']:
    if i in pos: swe.setdefault(d[:10].replace('-',''),np.full(N,np.nan,'float32'))[pos[i]]=v
def truth(run,days):
    D=lambda k:(run+timedelta(days=k)).strftime('%Y%m%d');na=np.full(N,np.nan,'float32')
    dep=sum(obs.get(D(k),na) for k in range(1,days+1))
    inc=[swe.get(D(k+1),na)-swe.get(D(k),na) for k in range(days)]
    return np.where(sno,sum(np.where(np.isnan(x),np.nan,np.maximum(x,0)) for x in inc),dep)   # SNOTEL: inches of water; others: inches of snow
def frac(t):return 1/(1+np.exp((t-274.15)/.8))
out=[]
for f in sorted(glob.glob(S+'/runs/**/2*.npz',recursive=True)):
    z=np.load(f);d=os.path.basename(f)[:8];run=datetime.strptime(d,'%Y%m%d');new=d>'20261101'
    slr=np.nan_to_num(z['slr']);ratio=np.where(slr<=0,10,np.clip(slr,5,25));nb=np.nan_to_num(z['nbm_in'])
    P={'NBM':(nb,nb/ratio)}
    G={'ecmwf':.1 if new else .25,'gfs':.25}|({'gdps':.15} if new else {})
    for m,st in G.items():
        sf=np.maximum(z[m+'_sf'],0)/25.4;tp=np.maximum(z[m+'_tp'],0)/25.4;t=(z[m+'_t'][:-1]+z[m+'_t'][1:])/2;fac,dz=T[st]
        s0=np.where(tp>1e-4,np.clip(sf/np.maximum(tp,1e-4),0,1),0)
        shift=np.clip(s0+frac(t-.0065*dz)-frac(t),0,1)   # change the model's own snow share by what the height difference implies
        for n,w in(('raw',sf),('slope',sf*fac),('slope+height',tp*fac*shift)):P[m+' '+n]=(w*ratio,w)
    for n in('raw','slope','slope+height'):P['MIX '+n]=tuple(np.mean([P[f'{m} {n}'][q] for m in G],0) for q in(0,1))
    P['half NBM, half MIX slope+height']=tuple((P['NBM'][q]+P['MIX slope+height'][q])/2 for q in(0,1))
    for days in(3,7):
        o=truth(run,days);pr={n:np.where(sno,v[1][:days*4].sum(0),v[0][:days*4].sum(0)) for n,v in P.items()};out.append((d,new,days,o,pr))
pickle.dump(out,open(S+'/scored.pkl','wb'))
west=LON<-104
GR={'Mountain gauges (water in)':sno,'Western stations (snow in)':~sno&west&(LON<-104),'Eastern stations (snow in)':~sno&~west}
rng=np.random.default_rng(0)
for new,title in((False,'LAST WINTER, 20 weeks, ECMWF+GFS'),(True,'LAST 4 WEEKS, all three models')):
    for days in(3,7):
        for g,mask in GR.items():
            K=[(d,o,p) for d,nw,dd,o,p in out if nw==new and dd==days];names=list(K[0][2]);mn=.2 if 'water' in g else 1
            use=[mask&np.isfinite(o)&((o>=mn)|(np.mean([p['NBM'],p['MIX raw']],0)>=mn)) for _,o,p in K];n=sum(u.sum() for u in use)
            if n<30:print(title,days,g,'only',n);continue
            print(f'\n{title} | {days}-day | {g} | {n} cases, mean measured {np.concatenate([o[u] for (_,o,_),u in zip(K,use)]).mean():.2f}')
            base=[np.abs(p['NBM'][u]-o[u]) for (_,o,p),u in zip(K,use)]
            for nme in names:
                e=[p[nme][u]-o[u] for (_,o,p),u in zip(K,use)];a=np.concatenate(e);ob=np.concatenate([o[u] for (_,o,_),u in zip(K,use)])
                dif=np.array([np.abs(x).sum()-b.sum() for x,b in zip(e,base)]);ct=np.array([len(x) for x in e])
                B=rng.integers(0,len(K),(2000,len(K)));bs=dif[B].sum(1)/np.maximum(ct[B].sum(1),1)
                print(f'  {nme:32} typical miss {np.abs(a).mean():.2f}  bias {a.mean():+.2f}  corr {np.corrcoef(a+ob,ob)[0,1]:.2f}  vs NBM {100*dif.sum()/sum(b.sum() for b in base):+.0f}% [{100*np.percentile(bs,5)*n/sum(b.sum() for b in base):+.0f},{100*np.percentile(bs,95)*n/sum(b.sum() for b in base):+.0f}]')
            ms=[m for m in('ecmwf','gfs','gdps') if m+' raw' in names]
            for v in('raw','slope+height'):
                hit=np.concatenate([(o[u]>=np.min([p[f'{m} {v}'][u] for m in ms],0)-mn/2)&(o[u]<=np.max([p[f'{m} {v}'][u] for m in ms],0)+mn/2) for (_,o,p),u in zip(K,use)]);print(f'  measured amount inside the {v} low-high range: {100*hit.mean():.0f}%')
