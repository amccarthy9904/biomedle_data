"""Three more Maldives layouts from finer WorldCover data. Run from island_mockups. Writes maldives-{a,b,c}.webp and maldives.html."""
import sys,os,io,math; sys.path.insert(0,'src')
import numpy as np, draw as D
from PIL import Image
from concurrent.futures import ThreadPoolExecutor,ProcessPoolExecutor
from islands import ISLANDS
A={n:ISLANDS['maldives'][n] for n in('Baa','Malé','Ari','Laamu','Huvadhu','Addu')}
B={'North':(72.55,4.72,73.85,7.14),'Centre':(72.55,2.10,73.85,4.76),'South':(72.55,-0.74,73.85,2.20)}
C={'Hanimaadhoo':(73.135,6.715,73.20,6.795),'Kulhudhuffushi':(73.045,6.60,73.09,6.65),'Malé and Hulhumalé':(73.485,4.16,73.565,4.25),'Isdhoo':(73.53,2.09,73.59,2.18),
   'Gan (Laamu)':(73.505,1.895,73.555,1.99),'Thinadhoo':(72.98,0.515,73.015,0.545),'Fuvahmulah':(73.39,-.34,73.46,-.25),'Hithadhoo':(73.06,-.665,73.125,-.565)}
SETS={'a':(A,3),'b':(B,3),'c':(C,4)}
SIZE={'a':(2048,1500),'b':(2048,1750),'c':(2048,1200)}; STY={'a':(3.5,2),'b':(3,1.6),'c':(1,3)}
def get(j):
    o,n,b=j; p=f'src/all/opt{o}_{n}.png'
    if os.path.exists(p): return n,'cached'
    import ee,requests
    im=ee.ImageCollection('ESA/WorldCover/v200').first().select('Map'); im=im.neq(80).And(im.neq(0)).unmask(0).visualize(min=0,max=1)
    w,s,e,t=b; k=max(1,math.ceil((t-s)/.0000833/2400)); k=min(k,3) if o=='a' else 1 if o=='c' else 3   # k x 1 strips
    h=(t-s)/k; rows=[]
    for i in range(k):
        r=requests.get(im.getThumbURL({'region':ee.Geometry.Rectangle([w,t-(i+1)*h,e,t-i*h],None,False),'dimensions':max(600,min(3000,round(max(e-w,h)/.0000833))),'format':'png'}),timeout=100)
        r.raise_for_status(); rows.append(Image.open(io.BytesIO(r.content)).convert('L'))
    W=min(r.width for r in rows); o_=Image.new('L',(W,sum(r.height for r in rows))); y=0
    for r in rows: o_.paste(r,(0,y)); y+=r.height
    o_.save(p); return n,o_.size,'m/px %.0f'%((e-w)*111300/W)
def one(j):
    o,n,b,w,h=j; g,s=STY[o]; a=(np.asarray(Image.open(f'src/all/opt{o}_{n}.png'))>127).astype(float)
    if o!='b': ys,xs=np.where(a>0); a=a[ys.min():ys.max()+1,xs.min():xs.max()+1]
    K=D.SS; W,H,g,s=w*K,h*K,g*K,s*K; m=int(g+3*s); f=min((W-2*m)/a.shape[1],(H-2*m)/a.shape[0])
    im=Image.fromarray((a*255).astype('uint8')).resize((round(a.shape[1]*f),round(a.shape[0]*f)),Image.BICUBIC if f>1 else Image.BOX)
    d=(np.asarray(im)/255.>(.5 if f>1 or o=='c' else .12)).astype(float); c=np.zeros((H,W)); y,x=(H-d.shape[0])//2,(W-d.shape[1])//2; c[y:y+d.shape[0],x:x+d.shape[1]]=d
    q=D.blur(D.dilate(c,g),s); gy,gx=np.gradient(q); al=np.clip((q-.5)/np.maximum(np.hypot(gx,gy),1e-3)/K+.5,0,1)
    return np.asarray(Image.fromarray((al*255).astype('uint8')).resize((w,h),Image.LANCZOS))
if __name__=='__main__':
    import ee; ee.Initialize(project='biomedle-data')
    with ThreadPoolExecutor(6) as p:
        for r in p.map(get,[(o,n,b) for o,(q,_) in SETS.items() for n,b in q.items()]): print(*r,flush=True)
    figs=[]; L=80
    with ProcessPoolExecutor(4) as p:
        for o,(q,cols) in SETS.items():
            (W,H),slots=D.grid(list(q),*SIZE[o],cols); out=np.zeros((H,W,4),'uint8'); out[...,:3]=D.MOIST; lab=''
            for (n,x,y,w,h),t in zip(slots,p.map(one,[(o,n,q[n],w-24,h-L-10) for n,x,y,w,h in slots])):
                out[y+6:y+6+t.shape[0],x+12:x+12+t.shape[1],3]=t; lab+=f'<span style="left:{(x+w/2)/W*100:.1f}%;top:{(y+h-L/2)/H*100:.1f}%">{n}</span>'
            Image.fromarray(out,'RGBA').save(f'maldives-{o}.webp',quality=92,method=6,exact=True); figs.append((o,lab))
    now=open('index.html').read(); style=now.split('<style>')[1].split('</style>')[0]
    cur=now.split('<h3>Maldives: new</h3>')[1].split('</figure>')[0]+'</figure>'
    T={'a':('A: six atolls, larger','Six of the larger atolls, enlarged, not to scale.'),'b':('B: the whole chain in three parts','The island chain from north to south, in three parts.'),'c':('C: eight islands close up','Eight of the larger islands, enlarged, not to scale.')}
    cards='<div class="card"><h3>Current: 12 atolls</h3>'+cur+'</div>'+''.join(f'<div class="card"><h3>{T[o][0]}</h3><figure><div class="w"><img src="maldives-{o}.webp?v=1">{l}</div><figcaption>Biome map of Maldives. {T[o][1]}</figcaption></figure></div>' for o,l in figs)
    open('maldives.html','w').write('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Maldives options</title><style>'+style+'</style>'+''.join(f'<section class="{t}"><h2>{t} theme</h2><div class="r">{cards}</div></section>' for t in('light','dark')))
