"""Corner-aware fit: find the nib tips once, fit smooth runs between them."""
from PIL import Image, ImageFilter
import numpy as np, potrace, json, sys, subprocess, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _fit

SRC='/Users/ahmedali/.claude/image-cache/45040adf-ddb6-434b-a82a-bc07016f649e/51.png'
HERE=pathlib.Path(__file__).resolve().parent
S=4

def masks():
    a=np.asarray(Image.open(SRC).convert('RGB')).astype(int)
    r,g,b=a[...,0],a[...,1],a[...,2]
    return {'ink':(r<70)&(g<75)&(b<95),
            'gold':(r>140)&(r<235)&(g>110)&(g<195)&(b<150)&((r-b)>55)}, a.shape[:2]

def contour(m, blur):
    img=Image.fromarray((m*255).astype('uint8')).resize(
        (m.shape[1]*S,m.shape[0]*S),Image.NEAREST)
    bm=potrace.Bitmap(np.asarray(img.filter(ImageFilter.GaussianBlur(blur)))>127)
    cs=sorted(list(bm.trace(turdsize=800,alphamax=1.334)),
              key=lambda c:len(list(c)),reverse=True)
    pts=[]
    for seg in cs[0]:
        if seg.is_corner: pts.append((seg.c.x/S,seg.c.y/S))
        pts.append((seg.end_point.x/S,seg.end_point.y/S))
    P=np.array(pts)
    return P[np.r_[True, np.hypot(*np.diff(P,axis=0).T) > 1e-6]]

def resample(P, step):
    """Even arc-length samples: the fitter behaves badly on bunched points."""
    d=np.r_[0,np.cumsum(np.hypot(*np.diff(np.vstack([P,P[:1]]),axis=0).T))]
    n=max(24,int(d[-1]/step))
    t=np.linspace(0,d[-1],n,endpoint=False)
    Q=np.vstack([P,P[:1]])
    return np.column_stack([np.interp(t,d,Q[:,0]), np.interp(t,d,Q[:,1])])

def corners(P, win, thresh):
    """Indices where the outline genuinely turns - the nib tips."""
    n=len(P); out=[]
    for i in range(n):
        a=P[(i-win)%n]-P[i]; b=P[(i+win)%n]-P[i]
        na,nb=np.hypot(*a),np.hypot(*b)
        if na<1e-9 or nb<1e-9: continue
        ang=np.degrees(np.arccos(np.clip((a@b)/(na*nb),-1,1)))
        if ang < thresh: out.append((ang,i))
    out.sort()
    keep=[]
    for ang,i in out:
        if all(min(abs(i-j),n-abs(i-j)) > win*2 for j in keep): keep.append(i)
    return sorted(keep)

def fit_closed(P, tol, win, thresh):
    cs=corners(P,win,thresh)
    if len(cs)<2:
        return _fit.fit(P,tol)
    curves=[]
    for a,b in zip(cs, cs[1:]+cs[:1]):
        run = P[a:b+1] if b>a else np.vstack([P[a:],P[:b+1]])
        if len(run)<3: continue
        curves += _fit.fit(run, tol)
    return curves

def render(paths,hw):
    h,w=hw
    svg=(f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">'
         f'<rect width="{w}" height="{h}" fill="#fff"/>'
         +"".join(f'<path d="{d}" fill="#000"/>' for d in paths)+'</svg>')
    f=HERE/'_m.svg'; f.write_text(svg); g=HERE/'_m.png'
    subprocess.run(["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
      "--headless=new","--disable-gpu","--no-sandbox","--hide-scrollbars",
      "--force-device-scale-factor=1","--virtual-time-budget=4000",
      f"--window-size={w},{h}",f"--screenshot={g}",f"file://{f}"],capture_output=True)
    out=np.asarray(Image.open(g).convert('L'))<128
    f.unlink(); g.unlink(); return out

M,HW=masks()
print(f"{'blur':>5}{'tol':>6}{'IoU':>9}{'wrong':>8}{'ink':>6}{'gold':>6}{'corners':>9}{'worst smooth join':>19}")
best=None
for blur,tol,step in [(S*1.0,0.6,2.0),(S*1.5,0.8,2.5),(S*2.0,1.0,3.0),(S*2.5,1.2,3.0),(S*3.0,1.5,3.5)]:
    paths,segs,worst,ncorn={},{},0,0
    for k,m in M.items():
        P=resample(contour(m,blur), step)
        cs=corners(P,8,118); ncorn+=len(cs)
        cur=fit_closed(P,tol,8,118)
        paths[k]=_fit.to_path(cur); segs[k]=len(cur)
        # continuity inside smooth runs only; the tips are meant to be sharp
        for a,b in zip(cur,cur[1:]):
            va,vb=a[3]-a[2],b[1]-b[0]
            na,nb=np.hypot(*va),np.hypot(*vb)
            if na<1e-9 or nb<1e-9: continue
            ang=np.degrees(np.arccos(np.clip((va@vb)/(na*nb),-1,1)))
            if ang<60: worst=max(worst,ang)
    got=render(list(paths.values()),HW); want=M['ink']|M['gold']
    iou=(got&want).sum()/(got|want).sum()
    print(f"{blur:>5.0f}{tol:>6.1f}{iou*100:>8.2f}%{int((got^want).sum()):>8}"
          f"{segs['ink']:>6}{segs['gold']:>6}{ncorn:>9}{worst:>18.1f}°")
    score=iou      # fidelity decides; 90 cubics is ~4KB of SVG
    if best is None or score>best[0]: best=(score,iou,paths,segs,blur,tol)
json.dump(best[2],open(HERE/'_paths.json','w'))
print(f"\nkept blur {best[4]:.0f} tol {best[5]}: IoU {best[1]*100:.2f}%, "
      f"{best[3]['ink']}+{best[3]['gold']} segments")
