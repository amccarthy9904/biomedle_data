import numpy as np
from PIL import Image
T=['Nanumea','Niutao','Nanumaga','Nui','Vaitupu','Nukufetau','Funafuti','Nukulaelae','Niulakita']
G=(0x30,0x4A,0x00); SS=2; W,H=2048,900
def load(n,s='wc'): return (np.asarray(Image.open(f'src/isl10/{s}_{n}.png').convert('L'))>127).astype(float)
def blur(a,sig):
    fy=np.fft.fftfreq(a.shape[0])[:,None]; fx=np.fft.rfftfreq(a.shape[1])[None]
    return np.fft.irfft2(np.fft.rfft2(a)*np.exp(-2*np.pi**2*sig**2*(fx**2+fy**2)),a.shape)
def dilate(a,r):   # round brush
    y,x=np.ogrid[:a.shape[0],:a.shape[1]]; y=np.minimum(y,a.shape[0]-y); x=np.minimum(x,a.shape[1]-x)
    k=(x*x+y*y<=r*r).astype(float); return (np.fft.irfft2(np.fft.rfft2(a)*np.fft.rfft2(k),a.shape)>.5).astype(float)
def island(n,w,h,grow,sig):
    a=load(n)
    if n=='Nukulaelae': a=np.maximum(a,load(n,'ls')) if USE_LS else a
    ys,xs=np.where(a>0); a=a[ys.min():ys.max()+1,xs.min():xs.max()+1]
    w,h,grow,sig=[v*SS for v in(w,h,grow,sig)]; m=grow+3*sig
    s=min((w-2*m)/a.shape[1],(h-2*m)/a.shape[0])
    im=Image.fromarray((a*255).astype('uint8')).resize((max(1,round(a.shape[1]*s)),max(1,round(a.shape[0]*s))),Image.BICUBIC if s>1 else Image.BOX)
    c=np.zeros((h,w)); b=(np.asarray(im)/255.>(.5 if s>1 else .06)).astype(float)
    y,x=(h-b.shape[0])//2,(w-b.shape[1])//2; c[y:y+b.shape[0],x:x+b.shape[1]]=b
    f=blur(dilate(c,grow),sig)                        # round off every corner
    gy,gx=np.gradient(f); g=np.maximum(np.hypot(gx,gy),1e-3)
    return np.clip((f-.5)/g/SS+.5,0,1)                # one-pixel soft edge on the smooth contour
USE_LS=True
ATOLLS={'Nukufetau','Funafuti','Nukulaelae'}; SOLID={'Niutao','Nanumaga','Niulakita'}
A=np.zeros((H*SS,W*SS))
for i,n in enumerate(T):
    r,c=(0,i) if i<5 else (1,i-5); tw=W//5; x=(c*tw+(tw//2 if r else 0)+20)*SS; y=(r*H//2+6)*SS
    t=island(n,tw-40,H//2-76,*((8,4.5) if n in ATOLLS else (4,9) if n in SOLID else (5,7))); A[y:y+t.shape[0],x:x+t.shape[1]]=np.maximum(A[y:y+t.shape[0],x:x+t.shape[1]],t)
al=Image.fromarray((A*255).astype('uint8')).resize((W,H),Image.LANCZOS)
from PIL import ImageDraw
# fill pinholes: enclosed gaps under 150 px in the final image
v=np.asarray(al).copy(); hol=Image.fromarray(np.where(v<128,255,0).astype('uint8')).copy(); ImageDraw.floodfill(hol,(0,0),0)
left=np.asarray(hol).copy(); n=0
while left.any():
    y,x=np.argwhere(left)[0]; t=Image.fromarray(left).copy(); ImageDraw.floodfill(t,(int(x),int(y)),0); t=np.asarray(t)
    reg=(left>0)&(t==0); left=t.copy()
    assert reg.any()
    if reg.sum()<150:
        ys,xs=np.where(reg); v[max(0,ys.min()-3):ys.max()+4,max(0,xs.min()-3):xs.max()+4]=255; n+=1
al=Image.fromarray(v); print('pinholes filled',n)
o=Image.new('RGBA',(W,H),G+(0,)); o.putalpha(al); o.save('tuvalu-all.webp',quality=92,method=6)
print('coloured %',round(100*(np.asarray(al)>127).mean(),1))
