"""Draw the enlarged-island maps (all but Tuvalu, which is smooth.py) and the review page. Run from island_mockups.
Each island keeps its own scale. Files hold only biome-coloured pixels; names go in labels.json and the page."""
import sys,json,math,re; sys.path.insert(0,'src')
import numpy as np
from PIL import Image,ImageDraw
from concurrent.futures import ProcessPoolExecutor
from islands import ISLANDS
SS=2; LAB=80
js=open('../../../biomedle/src/game/biomes.js').read()
col=lambda b: tuple(int(re.search(re.escape(b)+r"'\s*:\s*'#([0-9A-Fa-f]{6})",js).group(1)[i:i+2],16) for i in(0,2,4))
MOIST=col('Tropical & Subtropical Moist Broadleaf Forests'); DRY=col('Tropical & Subtropical Dry Broadleaf Forests'); DESERT=col('Deserts & Xeric Shrublands')
COLOUR={'Yap':DRY,'Aldabra':DESERT}   # from RESOLVE Ecoregions, checked per island 2027-01-01
# WorldCover has nothing (or only part) for these
LSIB={'Agalega','Cargados Carajos','Tabuaeran','Teraina','Malden','Kanton','Chuuk','Sonsorol','Tobi','Coëtivy'}
RING,MID,SOLID,BIG=(8,4.5),(5,7),(4,9),(1,3)
STYLE={**{n:RING for c in('maldives','marshall islands') for n in ISLANDS[c]},**{n:MID for n in ISLANDS['kiribati']},
 'Fuvahmulah':SOLID,'Teraina':SOLID,'Malden':SOLID,'Nikunau':SOLID,'Kiritimati':(2,4),'Mauritius':BIG,'Rodrigues':BIG,'Agalega':SOLID,'Cargados Carajos':(7,5),
 'Palau':BIG,'Sonsorol':SOLID,'Tobi':SOLID,'Yap':BIG,'Chuuk':(3,4),'Pohnpei':BIG,'Kosrae':BIG,'Inner Islands':(2,3),'Aldabra':(2,4),
 'Cosmoledo':(6,5),'Astove':(4,5),'Farquhar':(6,5),'Coëtivy':SOLID,'Tongatapu':BIG,'Vavaʻu':BIG,'Haʻapai':(3,4),'Tofua and Kao':SOLID,'Niuafoʻou':(3,6),'Niuatoputapu':(4,6)}
NAME={'Palau':'Main islands','Tongatapu':'Tongatapu and ʻEua'}
def grid(names,W,H,cols):
    rows=math.ceil(len(names)/cols); return (W,H),[(n,i%cols*W//cols,i//cols*H//rows,W//cols,H//rows) for i,n in enumerate(names)]
LAYOUT={
 'maldives':grid(list(ISLANDS['maldives']),2048,1500,4),'marshall islands':grid(list(ISLANDS['marshall islands']),2048,1400,4),
 'kiribati':grid(list(ISLANDS['kiribati']),2048,1400,4),
 'mauritius':((1700,1400),[('Mauritius',0,0,1160,1400),('Rodrigues',1180,0,520,440),('Agalega',1180,440,520,500),('Cargados Carajos',1180,940,520,460)]),
 'palau':((1400,1400),[('Palau',0,0,960,1400),('Sonsorol',1060,300,280,360),('Tobi',1060,760,280,360)]),
 'micronesia, federated states of':grid(['Yap','Chuuk','Pohnpei','Kosrae'],1900,1500,2),
 'seychelles':((2048,1500),[('Inner Islands',0,0,1100,920),('Aldabra',1100,120,948,680),('Cosmoledo',0,940,512,560),('Astove',512,940,512,560),('Farquhar',1024,940,512,560),('Coëtivy',1536,940,512,560)]),
 'tonga':((2048,1500),[('Tongatapu',0,0,1024,900),('Vavaʻu',1024,0,1024,900),('Haʻapai',0,920,512,580),('Tofua and Kao',512,920,512,580),('Niuafoʻou',1024,920,512,580),('Niuatoputapu',1536,920,512,580)]),
}
NOTE={'maldives':'12 of the larger atolls, enlarged, not to scale.','marshall islands':'12 of the larger atolls, enlarged, not to scale.','kiribati':'12 of the larger islands, enlarged, not to scale.',
 'mauritius':'Smaller islands enlarged, not to scale.','palau':'Smaller islands enlarged, not to scale.','micronesia, federated states of':'Main islands of the four states, not to scale.',
 'seychelles':'Main islands, enlarged, not to scale.','tonga':'Main islands, not to scale.','tuvalu':'Islands enlarged, not to scale.'}
def blur(a,s):
    fy=np.fft.fftfreq(a.shape[0])[:,None]; fx=np.fft.rfftfreq(a.shape[1])[None]
    return np.fft.irfft2(np.fft.rfft2(a)*np.exp(-2*np.pi**2*s**2*(fx**2+fy**2)),a.shape)
def dilate(a,r):
    y,x=np.ogrid[:a.shape[0],:a.shape[1]]; y=np.minimum(y,a.shape[0]-y); x=np.minimum(x,a.shape[1]-x)
    return (np.fft.irfft2(np.fft.rfft2(a)*np.fft.rfft2((x*x+y*y<=r*r).astype(float)),a.shape)>.5).astype(float)
def holes(al,limit=150):   # fill enclosed gaps under `limit` px
    v=np.asarray(al).copy(); h=Image.fromarray(np.where(v<128,255,0).astype('uint8')).copy(); ImageDraw.floodfill(h,(0,0),0)
    left=np.asarray(h).copy()
    while left.any():
        y,x=np.argwhere(left)[0]; t=Image.fromarray(left).copy(); ImageDraw.floodfill(t,(int(x),int(y)),0); t=np.asarray(t).copy()
        ys,xs=np.where((left>0)&(t==0)); left=t
        if len(ys)<limit: v[max(0,ys.min()-3):ys.max()+4,max(0,xs.min()-3):xs.max()+4]=255
    return v
def tile(country,n,w,h):
    grow,sig=STYLE[n]; b=ISLANDS[country][n]
    i=Image.open(f'src/all/{"ls" if n in LSIB else "wc"}_{n}.png').convert('L')
    i=i.resize((max(1,round(i.width*math.cos(math.radians((b[1]+b[3])/2)))),i.height),Image.BOX)   # true shape away from the equator
    a=(np.asarray(i)>127).astype(float); ys,xs=np.where(a>0); a=a[ys.min():ys.max()+1,xs.min():xs.max()+1]
    W,H,grow,sig=[v*SS for v in(w,h,grow,sig)]; m=int(grow+3*sig); s=min((W-2*m)/a.shape[1],(H-2*m)/a.shape[0])
    im=Image.fromarray((a*255).astype('uint8')).resize((max(1,round(a.shape[1]*s)),max(1,round(a.shape[0]*s))),Image.BICUBIC if s>1 else Image.BOX)
    d=(np.asarray(im)/255.>(.5 if s>1 or STYLE[n]==BIG else .06)).astype(float)
    c=np.zeros((H,W)); y,x=(H-d.shape[0])//2,(W-d.shape[1])//2; c[y:y+d.shape[0],x:x+d.shape[1]]=d
    f=blur(dilate(c,grow),sig); gy,gx=np.gradient(f); g=np.maximum(np.hypot(gx,gy),1e-3)
    al=np.clip((f-.5)/g/SS+.5,0,1); al[0]=0
    return holes(Image.fromarray((al*255).astype('uint8')).resize((w,h),Image.LANCZOS),10**6 if n in('Mauritius','Rodrigues','Pohnpei','Kosrae') else 150)   # no lakes
def draw(k):
    (W,H),slots=LAYOUT[k]; out=np.zeros((H,W,4),'uint8'); out[...,:3]=MOIST; labels=[]
    for n,x,y,w,h in slots:
        t=tile(k,n,w-30,h-LAB-14); yy,xx=y+8,x+15; c=COLOUR.get(n,MOIST)
        out[yy:yy+t.shape[0],xx:xx+t.shape[1]]=np.dstack([np.full(t.shape,v,'uint8') for v in c]+[t])
        labels.append([NAME.get(n,n),round((x+w/2)/W*100,1),round((y+h-LAB/2)/H*100,1)])
    im=Image.fromarray(out,'RGBA'); im.save(f'new-{k}.webp',quality=92,method=6,exact=True)
    o=Image.open(f'../images/{k}.webp'); o.thumbnail((1200,1200)); o.save(f'today-{k}.webp',quality=85)
    return k,labels,(W,H)
if __name__=='__main__':
    with ProcessPoolExecutor(4) as p: res={k:(l,s) for k,l,s in p.map(draw,LAYOUT)}
    old=open('index.html').read() if 'tuvalu-four' in open('index.html').read() else open('src/index-first.html').read()
    open('src/index-first.html','w').write(old)
    sec=old.split('Tuvalu A: all nine')[1].split('</figure>')[0]
    res={'tuvalu':([[n,float(x),float(y)] for x,y,n in re.findall(r'left:([\d.]+)%;top:([\d.]+)%">([^<]+)<',sec)],(2048,900)),**res}
    json.dump({k:{'labels':l,'note':NOTE[k]} for k,(l,_) in res.items()},open('labels.json','w'),ensure_ascii=False,indent=1)
    style=old.split('<style>')[1].split('</style>')[0]
    T=lambda k:{'micronesia, federated states of':'Micronesia','marshall islands':'Marshall Islands'}.get(k,k.title())
    def fig(src,l,cap): return f'<figure><div class="w"><img src="{src}?v=4">'+''.join(f'<span style="left:{x}%;top:{y}%">{n}</span>' for n,x,y in l)+f'</div><figcaption>{cap}</figcaption></figure>'
    def row(th): return f'<section class="{th}"><h2>{th} theme</h2><div class="r">'+''.join(
        f'<div class="card"><h3>{T(k)}: {w}</h3>{f}</div>' for k,(l,_) in res.items() for w,f in(
        ('today',fig('tuvalu-today.webp' if k=='tuvalu' else f'today-{k}.webp',[],f'Biome map of {T(k)}')),
        ('new',fig('tuvalu-all.webp' if k=='tuvalu' else f'new-{k}.webp',l,f'Biome map of {T(k)}. {NOTE[k]}'))))+'</div></section>'
    open('index.html','w').write('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Island map mockups</title><style>'+style+'</style>'+row('light')+row('dark'))
