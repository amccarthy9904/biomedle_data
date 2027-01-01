"""Land masks of every island in islands.py, from ESA WorldCover (wc) and LSIB 2017 (ls). Run from island_mockups."""
import sys,os,math; sys.path.insert(0,'src')
import ee,requests
from PIL import Image
from concurrent.futures import ThreadPoolExecutor
from islands import ISLANDS
ee.Initialize(project='biomedle-data'); os.makedirs('src/all',exist_ok=True)
LS={'maldives':'Maldives','marshall islands':'Marshall Is','kiribati':'Kiribati','mauritius':'Mauritius','palau':'Palau',
    'micronesia, federated states of':'Micronesia, Fed States of','seychelles':'Seychelles','tonga':'Tonga'}
wc=ee.ImageCollection('ESA/WorldCover/v200').first().select('Map'); land=wc.neq(80).And(wc.neq(0)).unmask(0)
def f(j):
    c,n,src=j; b=ISLANDS[c][n]; p=f'src/all/{src}_{n}.png'
    if not os.path.exists(p):
        im=land if src=='wc' else ee.Image(0).byte().paint(ee.FeatureCollection('USDOS/LSIB/2017').filter(ee.Filter.eq('COUNTRY_NA',LS[c])),1)
        d=max(300,min(2000,round(max(b[2]-b[0],b[3]-b[1])/.0000833)))
        for t in range(4):
            r=requests.get(im.visualize(min=0,max=1).getThumbURL({'region':ee.Geometry.Rectangle(list(b),None,False),'dimensions':d,'format':'png'}),timeout=90)
            if r.ok and r.content[:4]==b'\x89PNG': break
        else: return c,n,src,'FAILED',r.text[:80]
        open(p,'wb').write(r.content)
    i=Image.open(p).convert('L'); h=sum(i.histogram()[128:]); px=(b[2]-b[0])/i.width*111.3
    return c[:10],n,src,i.size,'km2 %.1f'%(h*px*px*math.cos(math.radians(b[1])))
with ThreadPoolExecutor(8) as p:
    for r in p.map(f,[(c,n,s) for c in ISLANDS for n in ISLANDS[c] for s in('wc','ls')]): print(*r,flush=True)
