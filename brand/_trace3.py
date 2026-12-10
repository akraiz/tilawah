from PIL import Image, ImageFilter
import numpy as np, potrace, json, sys, subprocess, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _fit

SRC='/Users/ahmedali/.claude/image-cache/45040adf-ddb6-434b-a82a-bc07016f649e/51.png'
HERE=pathlib.Path(__file__).resolve().parent
S=3
def masks():
    a=np.asarray(Image.open(SRC).convert('RGB')).astype(int)
    r,g,b=a[...,0],a[...,1],a[...,2]
    return {'ink':(r<70)&(g<75)&(b<95),
            'gold':(r>140)&(r<235)&(g>110)&(g<195)&(b<150)&((r-b)>55)}, a.shape[:2]
def contour(m):
    img=Image.fromarray((m*255).astype('uint8')).resize((m.shape[1]*S,m.shape[0]*S),Image.NEAREST)
    bm=potrace.Bitmap(np.asarray(img.filter(ImageFilter.GaussianBlur(S*1.1)))>127)
    cs=sorted(list(bm.trace(turdsize=600,alphamax=1.334)),key=lambda c:len(list(c)),reverse=True)
    pts=[]
    for seg in cs[0]:
        if seg.is_corner: pts.append((seg.c.x/S,seg.c.y/S))
        pts.append((seg.end_point.x/S,seg.end_point.y/S))
    P=np.array(pts)
    # drop duplicate consecutive points; the fitter needs distinct samples
    keep=np.r_[True, (np.hypot(*np.diff(P,axis=0).T) > 1e-6)]
    return P[keep]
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
C={k:contour(m) for k,m in M.items()}
print(f"contours: ink {len(C['ink'])} pts, gold {len(C['gold'])} pts\n")
print(f"{'tol':>5}{'IoU':>9}{'wrong px':>10}{'ink segs':>10}{'gold segs':>11}{'max joint break':>17}")
best=None
for tol in [float(x) for x in sys.argv[1:]] or [0.4,0.8,1.5,2.5,4.0]:
    paths,segs,brk={},{},0
    for k,P in C.items():
        cur=_fit.fit(P, tol)
        paths[k]=_fit.to_path(cur); segs[k]=len(cur)
        brk=max(brk,_fit.joint_breaks(cur))
    got=render(list(paths.values()),HW); want=M['ink']|M['gold']
    iou=(got&want).sum()/(got|want).sum(); wrong=int((got^want).sum())
    print(f"{tol:>5}{iou*100:>8.2f}%{wrong:>10}{segs['ink']:>10}{segs['gold']:>11}{brk:>16.1f}°")
    if best is None or iou>best[1]: best=(tol,iou,paths)
json.dump(best[2],open(HERE/'_paths.json','w'))
print(f"\nkept tol {best[0]} at IoU {best[1]*100:.2f}%")
