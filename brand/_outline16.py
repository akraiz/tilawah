"""Expand the small cut's outline into geometry.

mark-16.svg thickened its shapes with a stroke around filled paths. That draws
correctly but leaves the silhouette defined by a stroke setting rather than by
the path, so a renderer that ignores stroke, or a conversion that drops it,
changes the shape. The bolded form is rendered once and retraced here, so the
file ships as outlines like the master.
"""
import json, pathlib, re, subprocess, sys
import numpy as np, potrace
from PIL import Image, ImageFilter
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _fit

HERE = pathlib.Path(__file__).resolve().parent
BIG  = 2048
raw  = json.load(open(HERE/'_paths.json'))

ARGS={'M':1,'L':1,'C':3,'Z':0}; TOK=re.compile(r'[MLCZ]|-?\d+(?:\.\d+)?')
def transform(d,s,tx,ty):
    t=TOK.findall(d); out=[]; i=0
    while i<len(t):
        c=t[i]; i+=1; n=ARGS[c]*2; v=[float(x) for x in t[i:i+n]]; i+=n
        out.append(c+(" "+" ".join(f"{v[k]*s+tx:.3f},{v[k+1]*s+ty:.3f}"
                                   for k in range(0,n,2)) if v else ""))
    return " ".join(out)
from svgpathtools import parse_path
def bbox(ps):
    xs=[];ys=[]
    for d in ps:
        a,b,c,e=parse_path(d).bbox(); xs+=[a,b]; ys+=[c,e]
    return min(xs),max(xs),min(ys),max(ys)
def fit(p,box,pad):
    x0,x1,y0,y1=bbox(p.values()); w,h=x1-x0,y1-y0
    s=(box*(1-2*pad))/max(w,h)
    return {k:transform(d,s,(box-w*s)/2-x0*s,(box-h*s)/2-y0*s) for k,d in p.items()}

BOLD_512 = float(sys.argv[1]) if len(sys.argv)>1 else 10.0
P = fit(raw, BIG, 0.03)
bold = BOLD_512 * (BIG/512)

out = {}
for name in ('ink','gold'):
    svg=(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {BIG} {BIG}" '
         f'width="{BIG}" height="{BIG}"><rect width="{BIG}" height="{BIG}" fill="#fff"/>'
         f'<path d="{P[name]}" fill="#000" stroke="#000" stroke-width="{bold}" '
         f'stroke-linejoin="round"/></svg>')
    f=HERE/'_o.svg'; f.write_text(svg); g=HERE/'_o.png'
    subprocess.run(["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
      "--headless=new","--disable-gpu","--no-sandbox","--hide-scrollbars",
      "--force-device-scale-factor=1","--virtual-time-budget=6000",
      f"--window-size={BIG},{BIG}",f"--screenshot={g}",f"file://{f}"],capture_output=True)
    m = np.asarray(Image.open(g).convert('L')) < 128
    f.unlink(); g.unlink()

    bm = potrace.Bitmap(np.asarray(Image.fromarray((m*255).astype('uint8'))
                                   .filter(ImageFilter.GaussianBlur(2))) > 127)
    cs = sorted(list(bm.trace(turdsize=1200, alphamax=1.334)),
                key=lambda c: len(list(c)), reverse=True)[:1]
    pts=[]
    for seg in cs[0]:
        if seg.is_corner: pts.append((seg.c.x,seg.c.y))
        pts.append((seg.end_point.x,seg.end_point.y))
    Q=np.array(pts); Q=Q[np.r_[True,np.hypot(*np.diff(Q,axis=0).T)>1e-6]]
    # back to the 512 master grid
    Q = Q*(512/BIG)
    curves=_fit.fit(Q, 0.6)
    out[name]=_fit.to_path(curves)
    print(f"  {name}: {len(curves)} cubics, {len(out[name])} chars")

json.dump(out, open(HERE/'_paths16.json','w'))
print("small cut expanded to outlines")
