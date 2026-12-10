"""Trace the two qalam strokes into a small, clean set of Bezier curves.

potrace follows the bitmap faithfully and gives ~200 segments of wobble.
A logo master wants a few dozen. So the dense contour is reduced with
Ramer-Douglas-Peucker, which keeps the two sharp nib tips (large deviation)
and drops the noise along the flanks, and a Catmull-Rom spline is then run
through what survives and written out as cubics.
"""
from PIL import Image, ImageFilter
import numpy as np, potrace, json, sys

SRC = '/Users/ahmedali/.claude/image-cache/45040adf-ddb6-434b-a82a-bc07016f649e/50.png'
S = 6

def masks():
    a = np.asarray(Image.open(SRC).convert('RGB')).astype(int)[:470]
    r, g, b = a[...,0], a[...,1], a[...,2]
    return {'ink':  (r<80)&(g<90)&(b<110),
            'gold': (r>150)&(r<230)&(g>120)&(g<190)&(b<140)}

def contour(m):
    img = Image.fromarray((m*255).astype('uint8')).resize(
        (m.shape[1]*S, m.shape[0]*S), Image.NEAREST)
    bm = potrace.Bitmap(np.asarray(img.filter(ImageFilter.GaussianBlur(S*1.2))) > 127)
    cs = sorted(list(bm.trace(turdsize=400, alphamax=1.334)),
                key=lambda c: len(list(c)), reverse=True)
    pts = []
    for seg in cs[0]:
        e = seg.end_point
        if seg.is_corner:
            pts.append((seg.c.x/S, seg.c.y/S))
        pts.append((e.x/S, e.y/S))
    return np.array(pts)

def rdp(P, eps):
    if len(P) < 3: return P
    a, b = P[0], P[-1]
    ab = b - a; L = np.hypot(*ab)
    if L == 0:
        d = np.hypot(*(P - a).T)
    else:
        # numpy 2 dropped the 2-D cross product, so take the z term directly
        v = P - a
        d = np.abs(ab[0]*v[:,1] - ab[1]*v[:,0]) / L
    i = int(d.argmax())
    if d[i] > eps:
        return np.vstack([rdp(P[:i+1], eps)[:-1], rdp(P[i:], eps)])
    return np.vstack([a, b])

def catmull(P, t=0.5):
    """Closed Catmull-Rom through P, as SVG cubics."""
    n = len(P)
    d = [f"M{P[0][0]:.1f},{P[0][1]:.1f}"]
    for i in range(n):
        p0, p1, p2, p3 = P[(i-1)%n], P[i], P[(i+1)%n], P[(i+2)%n]
        c1 = p1 + (p2 - p0) * (t/3)
        c2 = p2 - (p3 - p1) * (t/3)
        d.append(f"C{c1[0]:.1f},{c1[1]:.1f} {c2[0]:.1f},{c2[1]:.1f} {p2[0]:.1f},{p2[1]:.1f}")
    return "".join(d) + "Z"

eps = float(sys.argv[1]) if len(sys.argv) > 1 else 1.5
out = {}
for name, m in masks().items():
    C = contour(m)
    R = rdp(C, eps)
    if np.allclose(R[0], R[-1]): R = R[:-1]
    out[name] = catmull(R)
    print(f"{name}: {len(C)} traced -> {len(R)} anchors, {len(out[name])} chars")
json.dump(out, open('brand/_paths.json','w'))
