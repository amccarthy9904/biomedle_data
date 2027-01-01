import ee,requests,json
from PIL import Image
from concurrent.futures import ThreadPoolExecutor
ee.Initialize(project='biomedle-data')
T={'Nanumea':(-5.67,176.11),'Niutao':(-6.106,177.343),'Nanumaga':(-6.288,176.32),'Nui':(-7.225,177.16),'Vaitupu':(-7.478,178.68),'Nukufetau':(-8.0,178.37),'Funafuti':(-8.53,179.11),'Nukulaelae':(-9.38,179.85),'Niulakita':(-10.79,179.47)}
wc=ee.ImageCollection('ESA/WorldCover/v200').first().select('Map'); land=wc.neq(80).And(wc.neq(0)).unmask(0)
ls=ee.Image(0).byte().paint(ee.FeatureCollection('USDOS/LSIB/2017').filter(ee.Filter.eq('COUNTRY_NA','Tuvalu')),1)
def f(j):
    k,src=j; y,x=T[k]; m=Image.open(f'src/isl/wc_{k}.png').convert('L').point(lambda v:255 if v>127 else 0).getbbox(); d=.32/1600
    b=[x-.16+(m[0]-12)*d,y+.16-(m[3]+12)*d,x-.16+(m[2]+12)*d,y+.16-(m[1]-12)*d]
    if k=='Nukulaelae': b=[179.78,-9.46,179.90,-9.32]
    u=(land if src=='wc' else ls).visualize(min=0,max=1).getThumbURL({'region':ee.Geometry.Rectangle(b,None,False),'dimensions':max(200,min(2400,round(max(b[2]-b[0],b[3]-b[1])/.0000833))),'format':'png'})
    open(f'src/isl10/{src}_{k}.png','wb').write(requests.get(u,timeout=60).content)
    i=Image.open(f'src/isl10/{src}_{k}.png').convert('L'); return k,src,i.size,i.histogram()[255]
with ThreadPoolExecutor(5) as p:
    for r in p.map(f,[(k,'wc') for k in T]+[('Nukulaelae','ls')]): print(*r)
