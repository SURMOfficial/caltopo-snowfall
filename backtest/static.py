# python static.py MONTH|dem OUT -> winter precip or elevation averaged onto the NBM grid
import sys,time,numpy as np,rasterio,rasterio.warp as w,pickle
from concurrent.futures import ThreadPoolExecutor
k,S=sys.argv[1:];t0=time.time();_,_,crs,tr=pickle.load(open(S+'/all.pkl','rb'))
url='https://os.zhdk.cloud.switch.ch/chelsav2/GLOBAL/climatologies/1981-2010/pr/CHELSA_pr_%s_1981-2010_V.2.1.tif'%k if k!='dem' else 'https://www.ngdc.noaa.gov/mgg/global/relief/ETOPO2022/data/30s/30s_surface_elev_gtif/ETOPO_2022_v1_30s_N90W180_surface.tif'
with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR',GDAL_HTTP_MAX_RETRY=5,GDAL_HTTP_RETRY_DELAY=2,CPL_VSIL_CURL_CHUNK_SIZE=1048576):
    with rasterio.open('/vsicurl/'+url) as d: print(k,d.shape,d.profile.get('blockysize'),d.crs,d.scales,flush=True);T=d.transform;C=d.crs or 'EPSG:4326'
    def rd(i):
        a=62-i*2
        with rasterio.open('/vsicurl/'+url) as d:
            win=d.window(-145,a-2,-50,a).round_offsets().round_lengths();return d.read(1,window=win).astype('float32'),d.window_transform(win)
    with ThreadPoolExecutor(5) as p: P=list(p.map(rd,range(23)))
a=np.vstack([x[0] for x in P]);out=np.zeros((1597,2345),'float32')
if k!='dem': a*=.1
w.reproject(a,out,src_transform=P[0][1],src_crs=C,dst_transform=tr,dst_crs=crs,resampling=w.Resampling.average,dst_nodata=np.nan)
np.save(f'{S}/bt/st_{k}.npy',out);print(k,out.shape,np.nanmin(out),np.nanmean(out),np.nanmax(out),round(time.time()-t0),'s')
