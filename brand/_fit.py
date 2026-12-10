"""Schneider's least-squares cubic fitting.

Running a Catmull-Rom spline through RDP points trades fidelity against
anchor count and gives neither cleanly: the points are chosen for deviation,
not for where a curve naturally wants a control point, so the result either
wobbles or drifts. This fits the fewest cubics that stay inside a tolerance,
and joins them tangent-continuous by construction, so smoothness is a
property of the fit rather than something measured and hoped for.
"""
import numpy as np

def _q(b, t):
    mt = 1-t
    return (mt**3)[:,None]*b[0] + (3*mt**2*t)[:,None]*b[1] \
         + (3*mt*t**2)[:,None]*b[2] + (t**3)[:,None]*b[3]

def _chord(P):
    d = np.r_[0, np.cumsum(np.hypot(*np.diff(P,axis=0).T))]
    return d/d[-1] if d[-1] else d

def _bezier(P, u, t1, t2):
    A = np.zeros((len(u),2,2))
    mt = 1-u
    A[:,0] = t1*(3*mt**2*u)[:,None]
    A[:,1] = t2*(3*mt*u**2)[:,None]
    p0, p3 = P[0], P[-1]
    tmp = P - ((mt**3)[:,None]*p0 + (u**3)[:,None]*p3)
    c = np.array([[ (A[:,0]*A[:,0]).sum(), (A[:,0]*A[:,1]).sum() ],
                  [ (A[:,0]*A[:,1]).sum(), (A[:,1]*A[:,1]).sum() ]])
    x = np.array([ (A[:,0]*tmp).sum(), (A[:,1]*tmp).sum() ])
    det = c[0,0]*c[1,1] - c[0,1]*c[1,0]
    seg = np.hypot(*(p3-p0))
    if abs(det) < 1e-12:
        a1 = a2 = seg/3
    else:
        a1 = (x[0]*c[1,1] - c[0,1]*x[1])/det
        a2 = (c[0,0]*x[1] - x[0]*c[1,0])/det
        if a1 < 1e-6 or a2 < 1e-6: a1 = a2 = seg/3
    return np.array([p0, p0+t1*a1, p3+t2*a2, p3])

def _err(P, b, u):
    d = _q(b,u) - P
    e = (d*d).sum(1)
    i = int(e.argmax())
    return e[i], i

def _reparam(P, b, u):
    d1 = 3*(b[1]-b[0]); d2 = 3*(b[2]-b[1]); d3 = 3*(b[3]-b[2])
    out = u.copy()
    for k,t in enumerate(u):
        mt = 1-t
        q  = _q(b, np.array([t]))[0] - P[k]
        q1 = mt**2*d1 + 2*mt*t*d2 + t**2*d3
        q2 = 6*mt*(d2-d1) + 6*t*(d3-d2)
        den = (q1*q1).sum() + (q*q2).sum()
        if abs(den) > 1e-12: out[k] = t - (q*q1).sum()/den
    return np.clip(out, 0, 1)

def fit(P, tol, t1=None, t2=None, depth=0):
    if len(P) < 3:
        seg = np.hypot(*(P[-1]-P[0]))
        return [np.array([P[0], P[0]+(P[-1]-P[0])/3, P[0]+2*(P[-1]-P[0])/3, P[-1]])]
    n = lambda v: v/ (np.hypot(*v) or 1)
    if t1 is None: t1 = n(P[1]-P[0])
    if t2 is None: t2 = n(P[-2]-P[-1])
    u = _chord(P)
    b = _bezier(P, u, t1, t2)
    e, i = _err(P, b, u)
    if e < tol*tol: return [b]
    # Always try to improve the fit before giving up and splitting. Gating
    # this on the first error being small meant a long run was subdivided on
    # sight and never refined, so the curve count stayed high however loose
    # the tolerance was set.
    # Refine a few times, then split. Refining unconditionally and for longer
    # produced MORE curves, not fewer: a reparameterised fit that is still out
    # of tolerance splits at a different place and the halves fit worse.
    if e < (tol*6)**2 and depth < 20:
        for _ in range(16):
            u = _reparam(P, b, u); b = _bezier(P, u, t1, t2)
            e, i = _err(P, b, u)
            if e < tol*tol: return [b]
    i = max(1, min(i, len(P)-2))
    c = n(P[i-1]-P[i+1])
    return fit(P[:i+1], tol, t1,  c, depth+1) + fit(P[i:], tol, -c, t2, depth+1)

def to_path(curves):
    d = [f"M {curves[0][0][0]:.2f},{curves[0][0][1]:.2f}"]
    for b in curves:
        d.append(f"C {b[1][0]:.2f},{b[1][1]:.2f} {b[2][0]:.2f},{b[2][1]:.2f} "
                 f"{b[3][0]:.2f},{b[3][1]:.2f}")
    return " ".join(d) + " Z"

def joint_breaks(curves):
    """Largest tangent discontinuity between consecutive cubics, in degrees."""
    worst = 0.0
    for a, b in zip(curves, curves[1:] + curves[:1]):
        va = a[3]-a[2]; vb = b[1]-b[0]
        na, nb = np.hypot(*va), np.hypot(*vb)
        if na < 1e-9 or nb < 1e-9: continue
        cos = np.clip((va@vb)/(na*nb), -1, 1)
        worst = max(worst, float(np.degrees(np.arccos(cos))))
    return worst
