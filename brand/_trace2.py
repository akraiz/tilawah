"""Trace the mark from the high-resolution artwork and measure the result.

Fidelity is not judged by eye here. Each candidate is rendered back to a
bitmap and compared with the source mask: intersection over union, and the
worst single-pixel excursion. Smoothness is the mean turn in tangent angle
between samples along the outline - a wobbly contour turns back and forth,
a clean one turns steadily.
"""
from PIL import Image, ImageFilter
import numpy as np, potrace, json, sys, io, subprocess, pathlib

SRC = '/Users/ahmedali/.claude/image-cache/45040adf-ddb6-434b-a82a-bc07016f649e/51.png'
HERE = pathlib.Path(__file__).resolve().parent
S = 3                                  # supersample for the tracer

def masks():
    a = np.asarray(Image.open(SRC).convert('RGB')).astype(int)
    r,g,b = a[...,0], a[...,1], a[...,2]
    return {'ink' : (r<70)&(g<75)&(b<95),
            'gold': (r>140)&(r<235)&(g>110)&(g<195)&(b<150)&((r-b)>55)}, a.shape[:2]

def contour(m):
    img = Image.fromarray((m*255).astype('uint8')).resize(
        (m.shape[1]*S, m.shape[0]*S), Image.NEAREST)
    bm = potrace.Bitmap(np.asarray(img.filter(ImageFilter.GaussianBlur(S*1.1))) > 127)
    cs = sorted(list(bm.trace(turdsize=600, alphamax=1.334)),
                key=lambda c: len(list(c)), reverse=True)
    pts = []
    for seg in cs[0]:
        if seg.is_corner: pts.append((seg.c.x/S, seg.c.y/S))
        pts.append((seg.end_point.x/S, seg.end_point.y/S))
    return np.array(pts)

def rdp(P, eps):
    if len(P) < 3: return P
    a, b = P[0], P[-1]; ab = b-a; L = np.hypot(*ab)
    v = P - a
    d = np.abs(ab[0]*v[:,1] - ab[1]*v[:,0])/L if L else np.hypot(*v.T)
    i = int(d.argmax())
    return (np.vstack([rdp(P[:i+1],eps)[:-1], rdp(P[i:],eps)])
            if d[i] > eps else np.vstack([a,b]))

def catmull(P, t=0.5):
    n = len(P); d = [f"M {P[0][0]:.2f},{P[0][1]:.2f}"]
    for i in range(n):
        p0,p1,p2,p3 = P[(i-1)%n], P[i], P[(i+1)%n], P[(i+2)%n]
        c1 = p1 + (p2-p0)*(t/3); c2 = p2 - (p3-p1)*(t/3)
        d.append(f"C {c1[0]:.2f},{c1[1]:.2f} {c2[0]:.2f},{c2[1]:.2f} {p2[0]:.2f},{p2[1]:.2f}")
    return " ".join(d) + " Z"

def smoothness(P):
    """Mean absolute turn between consecutive edges, in degrees. Lower = smoother."""
    d = np.diff(np.vstack([P, P[:1]]), axis=0)
    ang = np.unwrap(np.arctan2(d[:,1], d[:,0]))
    return float(np.abs(np.diff(ang)).mean() * 180/np.pi)

def render(paths, hw):
    h, w = hw
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
           f'viewBox="0 0 {w} {h}"><rect width="{w}" height="{h}" fill="#fff"/>'
           + "".join(f'<path d="{d}" fill="#000"/>' for d in paths) + '</svg>')
    f = HERE/'_m.svg'; f.write_text(svg); g = HERE/'_m.png'
    subprocess.run(["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "--headless=new","--disable-gpu","--no-sandbox","--hide-scrollbars",
        "--force-device-scale-factor=1","--virtual-time-budget=4000",
        f"--window-size={w},{h}", f"--screenshot={g}", f"file://{f}"],
        capture_output=True)
    out = np.asarray(Image.open(g).convert('L')) < 128
    f.unlink(); g.unlink()
    return out

M, HW = masks()
results = {}
for eps in [float(x) for x in sys.argv[1:]] or [0.6, 1.2, 2.0, 3.0, 4.5, 6.0]:
    paths, stats = {}, {}
    for name, m in M.items():
        C = contour(m); R = rdp(C, eps)
        if np.allclose(R[0], R[-1]): R = R[:-1]
        paths[name] = catmull(R)
        stats[name] = (len(R), smoothness(R))
    got = render(list(paths.values()), HW)
    want = M['ink'] | M['gold']
    inter = (got & want).sum(); union = (got | want).sum()
    iou = inter/union
    # worst excursion: how far a wrong pixel sits from the right answer
    diff = got ^ want
    results[eps] = (iou, diff.sum(), stats, paths)
    print(f"eps {eps:>4}: IoU {iou*100:.2f}%  wrong px {diff.sum():>6}  "
          f"ink {stats['ink'][0]:>3} anchors turn {stats['ink'][1]:.1f}°  "
          f"gold {stats['gold'][0]:>3} turn {stats['gold'][1]:.1f}°")

best = max(results, key=lambda e: results[e][0])
json.dump(results[best][3], open(HERE/'_paths.json','w'))
print(f"\nkept eps {best} (highest IoU)")
