"""Final Maldives map (owner's choice B, 2027-01-01): the whole chain in three parts at one scale. Run after draw.py, from island_mockups.
Needs src/all/optb_*.png from maldives_options.py."""
import sys,json,re; sys.path.insert(0,'src')
import numpy as np, draw as D
from PIL import Image
from maldives_options import B
W,H,L,G,SG=2048,1750,80,3,1.6; K=D.SS; h=H-L-10; w=W//3-24
m={}
for n,(x0,y0,x1,y1) in B.items():
    a=(np.asarray(Image.open(f'src/all/optb_{n}.png'))>127).astype(float); r,c=a.shape
    lat=y1-(np.arange(r)+.5)/r*(y1-y0); lon=x0+(np.arange(c)+.5)/c*(x1-x0); LA,LO=lat[:,None],lon[None]
    if n=='North': a[lat<4.775]=0
    if n=='Centre': a[lat>=4.775]=0; a[(LA<2.19)&(LO>73.25)&(LO>73.42)]=0      # Laamu belongs to the south
    if n=='South': a[(LA>2.0)&(LO<73.42)]=0                                     # Thaa belongs to the centre
    ys,xs=np.where(a>0); print(n,'lat',round(lat[ys.max()],2),round(lat[ys.min()],2),'lon',round(lon[xs.min()],2),round(lon[xs.max()],2))
    m[n]=a[ys.min():ys.max()+1,xs.min():xs.max()+1]
pad=int(G*K+3*SG*K); f=min((h*K-2*pad)/max(a.shape[0] for a in m.values()),(w*K-2*pad)/max(a.shape[1] for a in m.values()))
out=np.zeros((H,W,4),'uint8'); out[...,:3]=D.MOIST; lab=[]
for i,(n,a) in enumerate(m.items()):
    im=Image.fromarray((a*255).astype('uint8')).resize((round(a.shape[1]*f),round(a.shape[0]*f)),Image.BOX); d=(np.asarray(im)/255.>.12).astype(float)
    c=np.zeros((h*K,w*K)); y,x=(c.shape[0]-d.shape[0])//2,(c.shape[1]-d.shape[1])//2; c[y:y+d.shape[0],x:x+d.shape[1]]=d
    q=D.blur(D.dilate(c,G*K),SG*K); gy,gx=np.gradient(q); al=np.clip((q-.5)/np.maximum(np.hypot(gx,gy),1e-3)/K+.5,0,1)
    X=i*W//3+12; out[6:6+h,X:X+w,3]=np.asarray(Image.fromarray((al*255).astype('uint8')).resize((w,h),Image.LANCZOS)); lab.append([n,round((i+.5)/3*100,1),round((H-L/2)/H*100,1)])
Image.fromarray(out,'RGBA').save('new-maldives.webp',quality=92,method=6,exact=True)
note='The island chain from north to south, in three parts.'
j=json.load(open('labels.json')); j['maldives']={'labels':lab,'note':note}; json.dump(j,open('labels.json','w'),ensure_ascii=False,indent=1)
s=open('index.html').read(); fig=f'<h3>Maldives: new</h3><figure><div class="w"><img src="new-maldives.webp?v=5">'+''.join(f'<span style="left:{x}%;top:{y}%">{n}</span>' for n,x,y in lab)+f'</div><figcaption>Biome map of Maldives. {note}</figcaption></figure>'
s=re.sub(r'<h3>Maldives: new</h3>.*?</figure>',lambda _:fig,s,flags=re.S); open('index.html','w').write(s)
