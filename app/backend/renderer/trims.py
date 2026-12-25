"""Pieces added to a cut garment: ribbed bands on its neck, cuffs and hem, a
roll or mock neck, a polo collar, a hood, a placket or zip, pockets. They grow out of the garment's own open
edges, so they fit any model, size and cut, and follow it in every pose
(`mhclo.Clothes.pieces`). `outfit3d.TRIMS` says which type wears what.

A garment whose edge isn't one clean ring (lined jackets, open fronts) is left
without that piece. Pure numpy; self-check: `python -m app.backend.renderer.trims`.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from typing import List, Optional

import numpy as np

from app.backend.renderer import collision, mhclo

STEP = 0.004    # m between the points round an edge: one rib is two of them
RIB = 0.0011    # m a rib stands out
# profiles: (metres on from the edge, metres outwards) per ring
CREW = ((0.003, 0.0018), (0.013, 0.0018), (0.016, 0.0), (0.015, -0.0025))
MOCK = ((0.004, 0.001), (0.020, 0.001), (0.036, 0.001), (0.040, 0.0), (0.038, -0.002))
ROLL = ((0.004, 0.001), (0.022, 0.001), (0.042, 0.002), (0.048, 0.005), (0.047, 0.009), (0.038, 0.012),
        (0.020, 0.013), (0.008, 0.012), (0.005, 0.009), (0.008, 0.005))
STAND = ((0.004, 0.001), (0.028, 0.001), (0.050, 0.002), (0.054, 0.0), (0.050, -0.002))


@dataclass(frozen=True)
class Neck:
    profile: tuple                  # in the middle of the front
    back: Optional[tuple] = None    # ... of the back, as many rings; None: the same
    ribbed: bool = True
    gap: float = 0.0                # degrees each side of the front where it is open
    level: float = 0.4              # how level its top runs, whatever the neckline does
    snug: float = 1.0               # how close to the bare neck it closes


NECKS = {
    "crew": Neck(CREW), "mock": Neck(MOCK, snug=0.8), "roll": Neck(ROLL), "stand": Neck(STAND, ribbed=False, snug=0.55),
    "polo": Neck(((0.006, 0.001), (0.020, 0.001), (0.026, 0.002), (0.028, 0.005), (0.022, 0.009), (0.000, 0.014),
                  (-0.026, 0.020), (-0.028, 0.019), (-0.022, 0.016)),
                 ((0.006, 0.001), (0.024, 0.001), (0.032, 0.002), (0.034, 0.005), (0.028, 0.009), (0.012, 0.013),
                  (-0.006, 0.018), (-0.008, 0.017), (-0.004, 0.014)), ribbed=False, gap=9, level=0.0),
    # down on the back
    "hood": Neck(((0.004, 0.002), (0.012, 0.004), (0.018, 0.007), (0.019, 0.012), (0.014, 0.017), (0.006, 0.019),
                  (-0.002, 0.019), (-0.010, 0.017), (-0.015, 0.014), (-0.016, 0.010), (-0.012, 0.007)),
                 ((0.010, 0.002), (0.032, 0.006), (0.046, 0.017), (0.046, 0.034), (0.030, 0.050), (-0.010, 0.062),
                  (-0.060, 0.064), (-0.115, 0.054), (-0.150, 0.034), (-0.150, 0.016), (-0.125, 0.008)),
                 ribbed=False, level=0.0),
}


def band(height: float) -> tuple:
    """A cuff or a hem band."""
    return ((0.004, 0.0015), (0.5 * height, 0.0005), (height - 0.004, -0.0005), (height, -0.002), (height - 0.003, -0.004))


@dataclass(frozen=True)
class Trim:
    neck: Optional[str] = None   # NECKS
    cuffs: float = 0.0           # height in metres
    hem: float = 0.0
    buttons: int = 0             # on a placket from the neckline down
    zip: float = 0.0             # its length in metres, from the top of the neck
    pocket: Optional[str] = None  # "chest", "kangaroo"
    cords: bool = False          # the hood's drawstrings


@dataclass
class Edge:
    """One open edge of the garment, in order round it."""
    ids: np.ndarray      # (n,) vertices
    inner: np.ndarray    # (n,) per edge ids[i] -> ids[i + 1]: another vertex of its face
    face: np.ndarray     # (n,) that face


def edges(c: mhclo.Clothes) -> List[Edge]:
    """The garment's open edges that are simple closed rings."""
    count, owner = Counter(), {}
    for k, f in enumerate(c.faces):
        for i in range(len(f)):
            e = (min(f[i - 1], f[i]), max(f[i - 1], f[i]))
            count[e] += 1
            owner[e] = k
    near = defaultdict(list)
    for (a, b), n in count.items():
        if n == 1 and a != b:
            near[a].append(b)
            near[b].append(a)
    out, seen = [], set()
    for s in near:
        if s in seen:
            continue
        ring, prev, cur, clean = [], None, s, True
        while cur not in seen:
            seen.add(cur)
            ring.append(cur)
            clean &= len(near[cur]) == 2
            step = [x for x in near[cur] if x != prev]
            if not step:
                clean = False
                break
            prev, cur = cur, step[0]
        if not clean or cur != s or len(ring) < 6:
            continue
        pairs = [(min(a, b), max(a, b)) for a, b in zip(ring, ring[1:] + ring[:1])]
        faces = [owner[p] for p in pairs]
        inner = [next(x for x in c.faces[k] if x not in p) for k, p in zip(faces, pairs)]
        out.append(Edge(np.array(ring), np.array(inner), np.array(faces)))
    return out


def find(c: mhclo.Clothes, v: np.ndarray, m: mhclo.Marks) -> dict:
    """{"neck": Edge, "hem": Edge, "cuffs": [Edge, Edge]}, those that are there."""
    out, arms = {}, []
    middle = []
    for e in edges(c):
        p = v[e.ids]
        mid = p.mean(axis=0)
        s, d = m.on_arm(mid[None])
        if s[0] > 0.02 and d[0] < 0.10:
            arms.append((mid[0], float(s[0]), e))
        elif abs(mid[0]) < 0.03 and np.ptp(p[:, 0]) > 0.08 and p[:, 0].min() < 0 < p[:, 0].max():
            middle.append((mid[2], e))
    if middle:
        middle.sort(key=lambda t: t[0])
        shoulder = float(np.mean([s[2] for s in m.shoulders]))
        if middle[-1][0] > shoulder - 0.06:
            out["neck"] = middle[-1][1]
        if middle[0][0] < shoulder - 0.15:
            out["hem"] = middle[0][1]
    ends = [max((a for a in arms if (a[0] > 0) == left), key=lambda a: a[1], default=None) for left in (True, False)]
    if all(ends):
        out["cuffs"] = [e[2] for e in ends]
    return out


def _neck_table(body: np.ndarray, z0: float, z1: float):
    """The bare neck as ellipses: heights, middle y, half width, half depth."""
    p = body[:mhclo.BODY_VERTS]
    rows = []
    for z in np.arange(z0, z1, 0.01):
        q = p[(np.abs(p[:, 2] - z) < 0.008) & (np.abs(p[:, 0]) < 0.10)]
        if len(q) >= 8:
            rows.append((z, (q[:, 1].max() + q[:, 1].min()) / 2, np.ptp(q[:, 0]) / 2, np.ptp(q[:, 1]) / 2))
    return np.array(rows).T if len(rows) >= 2 else None


def _smooth_ring(a: np.ndarray, rounds: int) -> np.ndarray:
    for _ in range(rounds):
        a = (np.roll(a, 1, axis=0) + 2 * a + np.roll(a, -1, axis=0)) / 4
    return a


def _lifted(p: np.ndarray, surface, side: np.ndarray, gap: np.ndarray) -> np.ndarray:
    """`p` where it is inside the garment's cloth, or nearer than `gap`, moved out onto it."""
    near, _, normal, _ = surface.closest(p)
    if (normal * side).sum() < 0:
        normal = -normal
    short = gap - ((p - near) * normal).sum(axis=1)
    return p + normal * np.clip(short, 0, 0.08)[:, None]


def grow(c: mhclo.Clothes, rest_body: np.ndarray, e: Edge, profile: tuple, on: Optional[np.ndarray] = None,
         neck: Optional[Neck] = None) -> mhclo.Clothes:
    """`c` with rings of the `profile` added past its edge. `on`: the direction
    it goes on in, one for all (default: the way the cloth runs there);
    `neck`: up the body's neck, close to it."""
    v = c.fit(rest_body)
    n = len(e.ids)
    a, b, d = v[e.ids], v[np.roll(e.ids, -1)], v[e.inner]
    parts = np.maximum(1, np.round(np.linalg.norm(b - a, axis=1) / STEP).astype(int))
    seg = np.repeat(np.arange(n), parts)
    t = np.concatenate([np.arange(k) / k for k in parts])[:, None]
    start = a[seg] * (1 - t) + b[seg] * t

    along = b - a
    away = (a + b) / 2 - d
    away -= along * ((away * along).sum(1) / np.maximum((along ** 2).sum(1), 1e-12))[:, None]
    away /= np.maximum(np.linalg.norm(away, axis=1, keepdims=True), 1e-9)
    away = np.tile(on, (len(seg), 1)) if on is not None else _smooth_ring(away[seg], 12)
    away /= np.maximum(np.linalg.norm(away, axis=1, keepdims=True), 1e-9)
    tangent = _smooth_ring(np.roll(start, -1, axis=0) - np.roll(start, 1, axis=0), 6)
    out = np.cross(tangent, away)
    out /= np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-9)
    if (out * (start - start.mean(axis=0))).sum() < 0:
        out = -out

    table = _neck_table(rest_body, start[:, 2].min() - 0.01, start[:, 2].max() + 0.08) if neck else None
    if neck and table is None:
        return c
    rib = np.where(np.arange(len(seg)) % 2, RIB if neck is None or neck.ribbed else 0.0, 0.0)
    turn_at = int(np.argmax([q[0] for q in profile]))
    if neck:
        # how far round from the middle of the front: 0 there, 1 at the back
        yc = np.interp(start[:, 2], table[0], table[1])
        off = np.abs(np.arctan2(start[:, 0], -(start[:, 1] - yc)))
        behind = ((1 - np.cos(off)) / 2) ** 1.5
        shut = np.clip((np.degrees(off) - neck.gap) / 6, 0, 1) if neck.gap else np.ones(len(seg))
        cloth = collision.Surface(v, c.triangles()[0]) if min(q[0] for q in profile) < 0 else None
    rings = []
    for i, (h, o) in enumerate(profile):
        ridge = rib * (0 < i + 1 < len(profile))
        if neck:
            hb, ob = (neck.back or profile)[i]
            h, o = (h * (1 - behind) + hb * behind) * shut, (o * (1 - behind) + ob * behind) * shut
            k = np.clip(h / 0.022, 0, 1)
            k = k * k * (3 - 2 * k) if i < turn_at else shut
            k = k * neck.snug
            rise = h + neck.level * h / profile[turn_at][0] * (start[:, 2].mean() - start[:, 2])
            z = np.maximum(start[:, 2] + rise, start[:, 2])  # further down it hangs over the shoulders
            yc, rx, ry = (np.interp(z, table[0], table[k]) for k in (1, 2, 3))
            ang = np.arctan2((start[:, 1] - yc) / ry, start[:, 0] / rx)
            close = np.stack([(rx + 0.006) * np.cos(ang), yc + (ry + 0.006) * np.sin(ang), start[:, 2] + rise], 1)
            k = np.broadcast_to(k, len(seg))[:, None]
            p = (start + rise[:, None] * [0, 0, 1]) * (1 - k) + close * k
            away_from = np.stack([np.cos(ang), np.sin(ang), 0 * ang], 1)
            p += away_from * (o + ridge)[:, None]
            if cloth is not None and i > turn_at:
                p = _lifted(p, cloth, away_from, np.minimum(o, 0.004 + 0.5 * o) * shut)
                p = _smooth_ring(p, 0 if neck.gap else 10)
        else:
            p = start + away * h + out * (o + ridge)[:, None]
        rings.append(p)

    # the face at the edge takes the new points in, so nothing gapes
    nv, m = len(v), len(seg)
    first = np.flatnonzero(t[:, 0] == 0)
    between = np.flatnonzero(t[:, 0] > 0)
    ring0 = np.empty(m, int)
    ring0[first] = e.ids
    ring0[between] = nv + np.arange(len(between))
    faces, face_uvs, uvs = [list(f) for f in c.faces], [list(u) for u in c.face_uvs], [np.asarray(c.uvs)]
    n_uv = len(c.uvs)
    ua, ub = np.empty(n, int), np.empty(n, int)
    for i in range(n):
        f, u = faces[e.face[i]], face_uvs[e.face[i]]
        ua[i], ub[i] = u[f.index(e.ids[i])], u[f.index(e.ids[(i + 1) % n])]
    ring_uv = np.asarray(c.uvs)[ua[seg]] * (1 - t) + np.asarray(c.uvs)[ub[seg]] * t
    uvs.append(ring_uv)
    for i in range(n):
        f, u = faces[e.face[i]], face_uvs[e.face[i]]
        mids = [k for k in np.flatnonzero(seg == i) if t[k, 0] > 0]
        x, y = e.ids[i], e.ids[(i + 1) % n]
        at = f.index(x)
        if f[(at + 1) % len(f)] == y:
            r = (at + 1) % len(f)      # x is last: the new points go to the end
            order = mids
        else:
            r = at                     # y is last
            order = mids[::-1]
        f, u = f[r:] + f[:r], u[r:] + u[:r]
        # ... then turned so that the fan of triangles starts at a corner off the edge
        f, u = f + [int(ring0[k]) for k in order], u + [int(n_uv + k) for k in order]
        faces[e.face[i]], face_uvs[e.face[i]] = f[1:] + f[:1], u[1:] + u[:1]
    # which way round the garment's faces go along the edge
    f0 = c.faces[e.face[0]]
    forward = f0[(f0.index(e.ids[0]) + 1) % len(f0)] == e.ids[1]
    ids = [ring0] + [nv + len(between) + j * m + np.arange(m) for j in range(len(rings))]
    nxt = (np.arange(m) + 1) % m
    uv_ids = n_uv + np.arange(m)
    for lo, hi in zip(ids, ids[1:]):
        for k in range(m):
            q = [lo[nxt[k]], lo[k], hi[k], hi[nxt[k]]]
            w = [uv_ids[nxt[k]], uv_ids[k], uv_ids[k], uv_ids[nxt[k]]]
            if not forward:
                q, w = q[::-1], w[::-1]
            faces.append([int(x) for x in q])
            face_uvs.append([int(x) for x in w])

    points = np.vstack([start[between], *rings])
    who = np.concatenate([between] + [np.arange(m)] * len(rings))
    corners = np.stack([e.ids[seg], np.roll(e.ids, -1)[seg], e.inner[seg]], 1)[who]
    share = np.concatenate([1 - t, t, 0 * t], 1)[who]
    return replace(mhclo.attach(c, rest_body, corners, share, points), faces=faces, face_uvs=face_uvs,
                   uvs=np.vstack(uvs))


class Front:
    """The frontmost cloth of a garment, to lay flat pieces on: `put` points
    at (x, z), lifted off it, then `sewn` gives the garment with them on."""

    def __init__(self, c: mhclo.Clothes, rest_body: np.ndarray):
        self.c, self.rest = c, rest_body
        v = c.fit(rest_body)
        self.n = len(v)
        tv, tu = c.triangles()
        p = v[tv]
        normal = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
        keep = (p[:, :, 1].mean(1) < np.median(v[:, 1])) & (np.abs(normal[:, 1]) > 1e-9)
        self.tri, self.tuv, self.p = tv[keep], tu[keep], p[keep]
        self.corners, self.share, self.points, self.uvs, self.faces = [], [], [], [], []

    def at(self, x: float, z: float):
        """(triangle, weights, point) of the cloth there, or None."""
        p = self.p
        a, b, d = p[:, 0][:, [0, 2]], p[:, 1][:, [0, 2]], p[:, 2][:, [0, 2]]
        det = (b[:, 0] - a[:, 0]) * (d[:, 1] - a[:, 1]) - (d[:, 0] - a[:, 0]) * (b[:, 1] - a[:, 1])
        det = np.where(np.abs(det) < 1e-12, 1e-12, det)
        w1 = ((x - a[:, 0]) * (d[:, 1] - a[:, 1]) - (d[:, 0] - a[:, 0]) * (z - a[:, 1])) / det
        w2 = ((b[:, 0] - a[:, 0]) * (z - a[:, 1]) - (x - a[:, 0]) * (b[:, 1] - a[:, 1])) / det
        w = np.stack([1 - w1 - w2, w1, w2], 1)
        hit = np.flatnonzero(w.min(1) > -1e-6)
        if not len(hit):
            return None
        i = hit[np.argmin((w[hit] * p[hit, :, 1]).sum(1))]
        return i, w[i], (w[i][:, None] * p[i]).sum(0)

    def top(self, x: float = 0.0) -> Optional[float]:
        zs = self.p[:, :, 2]
        for z in np.arange(zs.max(), zs.min(), -0.004) if len(zs) else ():
            if self.at(x, z):
                return float(z)
        return None

    def put(self, x: float, z: float, lift: float, on=None) -> int:
        """`on`: a hit of `at` to stand on, (x, z) then being metres from it."""
        i, w, q = on or self.at(x, z)
        self.corners.append(self.tri[i])
        self.share.append(w)
        self.uvs.append((w[:, None] * np.asarray(self.c.uvs)[self.tuv[i]]).sum(0))
        self.points.append(q + (np.array([0.0, -lift, 0.0]) if on is None else np.array([x, -lift, z])))
        return len(self.points) - 1

    def sheet(self, rows: list) -> bool:
        """Rows (top to bottom) of (x, z, lift) from left to right, all as long.
        False, and nothing done, where there is no cloth under one."""
        if any(self.at(x, z) is None for r in rows for x, z, _ in r):
            return False
        g = [[self.put(*q) for q in r] for r in rows]
        for r0, r1 in zip(g, g[1:]):
            self.faces += [[r0[i], r1[i], r1[i + 1], r0[i + 1]] for i in range(len(r0) - 1)]
        return True

    def disc(self, x: float, z: float, r: float, low: float, high: float, tall: float = 1.0) -> None:
        on = self.at(x, z)
        if on is None:
            return
        ang = np.linspace(0, 2 * np.pi, 12, endpoint=False)
        rim = [self.put(r * np.cos(q), tall * r * np.sin(q), low, on) for q in ang]
        face = [self.put(0.9 * r * np.cos(q), 0.9 * tall * r * np.sin(q), high, on) for q in ang]
        self.faces += [[rim[i], rim[(i + 1) % 12], face[(i + 1) % 12], face[i]] for i in range(12)]
        self.faces.append(face)

    def sewn(self) -> mhclo.Clothes:
        if not self.faces:
            return self.c
        uv, first = np.array(self.uvs), len(self.c.uvs)
        face_uvs = []
        for f in self.faces:  # a face over a seam of the texture would smear all of it
            one = np.ptp(uv[f], axis=0).max() > 0.08
            face_uvs.append([first + f[0]] * len(f) if one else [first + i for i in f])
        out = mhclo.attach(self.c, self.rest, np.array(self.corners), np.array(self.share), np.array(self.points))
        return replace(out, faces=[*self.c.faces, *([i + self.n for i in f] for f in self.faces)],
                       face_uvs=[*self.c.face_uvs, *face_uvs], uvs=np.vstack([self.c.uvs, uv]))


def placket(c: mhclo.Clothes, rest_body: np.ndarray, buttons: int, spacing: float = 0.032) -> mhclo.Clothes:
    """A strip down the middle of the chest from the neckline, with buttons."""
    front, length, half = Front(c, rest_body), spacing * buttons + 0.012, 0.013
    top = front.top()
    if top is None or front.at(0.0, top - length - 0.05) is None:
        return c
    for start in (top - 0.002, top - 0.012):  # a round neckline is lower in the middle
        zs = np.linspace(start, top - length, 14)
        if front.sheet([[(-half, z, 0.0002), (-half, z, 0.0030), (0.0, z, 0.0032), (half, z, 0.0030), (half, z, 0.0002)]
                        for z in zs] + [[(x, zs[-1], 0.0002) for x in (-half, -half, 0.0, half, half)]]):
            for k in range(buttons):
                front.disc(0.0, start - 0.012 - k * spacing, 0.0070, 0.0032, 0.0060)
            break
    return front.sewn()


def zipper(c: mhclo.Clothes, rest_body: np.ndarray, length: float) -> mhclo.Clothes:
    """A closed zip from the top of the neck down: tape, teeth, slider."""
    front = Front(c, rest_body)
    top = front.top()
    if top is None or front.at(0.0, top - length - 0.03) is None:
        return c
    zs = np.arange(top - 0.004, top - length, -0.003)
    if front.sheet([[(-0.011, z, 0.0002), (-0.010, z, 0.0020), (-0.0035, z, 0.0022), (0.0, z, 0.0050 if k % 2 else 0.0030),
                     (0.0035, z, 0.0022), (0.010, z, 0.0020), (0.011, z, 0.0002)] for k, z in enumerate(zs)]):
        front.disc(0.0, zs[4], 0.0055, 0.0030, 0.0080, tall=1.5)
        front.disc(0.0, zs[4] - 0.018, 0.0035, 0.0050, 0.0070, tall=3.4)
    return front.sewn()


def pocket(c: mhclo.Clothes, rest_body: np.ndarray, m: mhclo.Marks, kind: str) -> mhclo.Clothes:
    """A patch pocket on the wearer's left chest, or a hoodie's front pouch above the hem."""
    front = Front(c, rest_body)
    if not len(front.p):
        return c
    if kind == "chest":
        x0, high, tall = 0.42 * abs(m.shoulders[0][0]) + 0.005, m.level(-1.3), 0.11
        half = lambda t: 0.045
        point = lambda s, t: 0.010 * (1 - abs(s)) * t  # the bottom comes to a point
    else:
        low = float(front.p[np.abs(front.p[:, :, 0]).max(1) < 0.10][:, :, 2].min(initial=np.inf))
        if not np.isfinite(low):
            return c
        x0, tall, point = 0.0, min(0.17, 0.38 * ((front.top() or low) - low)), lambda s, t: 0.0
        mid = front.p.mean(axis=1)
        along, off = m.on_arm(mid)
        level = (np.abs(mid[:, 2] - low - 0.12) < 0.06) & ((along <= 0) | (off > mhclo.ARM_R))
        wide = min(0.14, 0.75 * float(np.abs(front.p[level][:, :, 0]).max(initial=0.0)))
        high = low + tall + 0.055
        half = lambda t: wide * (0.6 + 0.4 * min(t / 0.6, 1.0))  # slanted openings for the hands
    ts, ss = np.linspace(0, 1, 10), np.linspace(-1, 1, 13)
    at = lambda s, t: (x0 + s * half(t), high - t * tall - point(s, t))
    lift = 0.0035 if kind == "chest" else 0.0070
    rows = [[(*at(s, t), 0.0002 if abs(s) == 1 else lift) for s in (-1, *ss * 0.985, 1)] for t in ts]
    rows = [[(x, z + 0.0005, 0.0002) for x, z, _ in rows[0]], *rows, [(x, z - 0.0005, 0.0002) for x, z, _ in rows[-1]]]
    front.sheet(rows)
    return front.sewn()


def cords(c: mhclo.Clothes, rest_body: np.ndarray, length: float = 0.15) -> mhclo.Clothes:
    """A hood's drawstrings, hanging from the front of the neck."""
    front, r = Front(c, rest_body), 0.0026
    for x, l in ((-0.030, length), (0.030, 0.93 * length)):
        top = front.top(x)
        if top is None:
            continue
        zs = np.linspace(top - 0.022, top - 0.022 - l, 16)
        if front.sheet([[(x - r, z, 0.0004), (x - 0.7 * r, z, 1.5 * r), (x, z, 2 * r), (x + 0.7 * r, z, 1.5 * r), (x + r, z, 0.0004)]
                        for z in zs]):
            front.disc(x, zs[-1], 0.0038, 0.0004, 0.0070, tall=2.2)
    return front.sewn()


def add(c: mhclo.Clothes, rest_body: np.ndarray, m: mhclo.Marks, trim: Trim) -> mhclo.Clothes:
    """`c` with its pieces. Bands take the place of the last centimetres of
    cloth, so the garment stays as long as it was cut."""
    v = c.fit(rest_body)
    there = find(c, v, m)
    kw = {}
    arm = float(np.linalg.norm(m.wrists[0] - m.shoulders[0]))
    if trim.cuffs and "cuffs" in there:
        end = min(float(m.on_arm(v[e.ids])[0].mean()) for e in there["cuffs"]) - trim.cuffs
        if end > 0.04:
            kw["sleeve"] = min(end / arm, 0.999)
    if trim.hem and "hem" in there:
        kw["hem"] = float(v[there["hem"].ids, 2].mean()) + trim.hem
    if kw:
        cut = mhclo.recut(c, rest_body, m, lengthen=False, **kw)
        again = find(cut, cut.fit(rest_body), m)
        if set(again) == set(there):  # else the cut frayed an edge: keep the plain one
            c, there = cut, again
        else:
            kw = {}
    if trim.buttons:
        c = placket(c, rest_body, trim.buttons)
    # every piece adds vertices at the end and only rewrites the faces at its own edge
    if trim.neck and "neck" in there:
        c = grow(c, rest_body, there["neck"], NECKS[trim.neck].profile,
                 neck=None if trim.neck == "crew" else NECKS[trim.neck])
    for e in there["cuffs"] if "sleeve" in kw else ():
        p = c.fit(rest_body)
        centre = p[e.ids] - p[e.ids].mean(axis=0)
        axis = np.linalg.svd(centre, full_matrices=False)[2][2]  # across the opening
        axis = axis * np.sign(axis @ (p[e.ids] - p[e.inner]).mean(axis=0))
        c = grow(c, rest_body, e, band(trim.cuffs), on=axis)
    if "hem" in kw:
        c = grow(c, rest_body, there["hem"], band(trim.hem), on=np.array([0.0, 0.0, -1.0]))
    # laid on what is there by now: the zip runs up the neck, the pouch stops above the band
    if trim.zip:
        c = zipper(c, rest_body, trim.zip)
    if trim.pocket:
        c = pocket(c, rest_body, m, trim.pocket)
    if trim.cords:
        c = cords(c, rest_body)
    return c


if __name__ == "__main__":
    def tube(p0, p1, r, steps, around=16):
        p0, p1 = np.array(p0, float), np.array(p1, float)
        ax = (p1 - p0) / np.linalg.norm(p1 - p0)
        e1 = np.cross(ax, [0.0, 1.0, 0.0])
        ang = np.linspace(0, 2 * np.pi, around, endpoint=False)
        ring = r * (np.cos(ang)[:, None] * e1 + np.sin(ang)[:, None] * np.array([0.0, 1.0, 0.0]))
        pts = np.vstack([p0 + (p1 - p0) * t + ring for t in np.linspace(0, 1, steps + 1)])
        return pts, [[j * around + i, j * around + (i + 1) % around, (j + 1) * around + (i + 1) % around, (j + 1) * around + i]
                     for j in range(steps) for i in range(around)]
    pair = lambda x, y, z: (np.array([x, y, z], float), np.array([-x, y, z], float))
    marks = mhclo.Marks(pair(0.17, 0, 1.4), pair(0.55, 0, 1.02), 0.95, 0.5, 0.08)
    pts, quads = [], []
    for part in (((0, 0, 0.85), (0, 0, 1.42), 0.13, 12), ((0.17, 0, 1.4), (0.55, 0, 1.02), 0.05, 10),
                 ((-0.17, 0, 1.4), (-0.55, 0, 1.02), 0.05, 10)):
        p, q = tube(*part)
        quads += [[i + sum(map(len, pts)) for i in f] for f in q]
        pts.append(p)
    pts.append(tube((0, 0, 1.38), (0, 0, 1.6), 0.06, 22)[0])  # the bare neck
    rest = np.vstack(pts)
    n = len(rest)
    shirt = mhclo.Clothes("shirt", np.repeat(np.arange(n)[:, None], 3, 1), np.tile([1.0, 0, 0], (n, 1)), np.zeros((n, 3)),
                          {}, np.zeros(0, int), quads, [list(q) for q in quads], rest[:, [0, 2]])
    there = find(shirt, rest, marks)
    assert set(there) == {"neck", "hem", "cuffs"} and abs(rest[there["neck"].ids, 2].mean() - 1.42) < 1e-6
    full = add(shirt, rest, marks, Trim(neck="roll", cuffs=0.05, hem=0.05, buttons=3))
    v = full.fit(rest)
    used = v[full.active_mask()]
    assert len(v) == len(full.active_mask()) and max(map(max, full.face_uvs)) < len(full.uvs)
    assert abs(used[:, 2].min() - 0.85) < 0.004 and 1.455 < used[:, 2].max() < 1.475      # as long as before, a neck higher
    assert abs(np.abs(used[:, 0]).max() - rest[:, 0].max()) < 0.02
    high = used[used[:, 2] > 1.45]
    assert np.hypot(high[:, 0], high[:, 1]).max() < 0.085                                  # close to the neck
    left = Counter((min(f[i - 1], f[i]), max(f[i - 1], f[i])) for f in full.faces for i in range(len(f)))
    assert max(left.values()) == 2, "more than two faces on an edge"
    sides = Counter((f[i - 1], f[i]) for f in full.faces for i in range(len(f)))
    assert max(sides.values()) == 1, "faces turned both ways"
    tv, tu = full.triangles()
    area = np.linalg.norm(np.cross(v[tv[:, 1]] - v[tv[:, 0]], v[tv[:, 2]] - v[tv[:, 0]]), axis=1)
    assert len(tv) == len(tu) and (area < 1e-10).mean() < 0.01, (area < 1e-10).mean()
    # every neck, and the flat pieces: on the front, just off the cloth
    for name in NECKS:
        w = add(shirt, rest, marks, Trim(neck=name))
        assert len(w.pieces) == 1 and np.isfinite(w.fit(rest)).all(), name
    hood = add(shirt, rest, marks, Trim(neck="hood"))
    back = hood.fit(rest)[n:]
    assert back[back[:, 1] > 0.1, 2].min() < 1.36 and np.hypot(back[:, 0], back[:, 1])[back[:, 2] < 1.40].min() > 0.12
    for kw, most in ((dict(zip=0.15), 0.012), (dict(pocket="chest"), 0.006), (dict(pocket="kangaroo"), 0.010), (dict(cords=True), 0.009)):
        w = add(shirt, rest, marks, Trim(**kw))
        q = w.fit(rest)[n:]
        off = np.hypot(q[:, 0], q[:, 1])
        assert len(q) and q[:, 1].max() < 0 and off.min() > 0.125 and off.max() < 0.13 + most + 0.004, (kw, off.min(), off.max())
        assert max(map(max, w.faces)) < len(w.fit(rest)) and max(map(max, w.face_uvs)) < len(w.uvs)
    # it turns with the garment: the whole body turned and moved
    q = np.radians(40)
    turn = np.eye(4)
    turn[:3, :3] = [[np.cos(q), 0, np.sin(q)], [0, 1, 0], [-np.sin(q), 0, np.cos(q)]]
    turn[:3, 3] = (0.1, 0.2, 0.3)
    posed = full.fit_skinned(rest, np.eye(4)[None], turn[None], np.zeros((n, 1), int), np.ones((n, 1)), rest)
    assert np.allclose(posed, v @ turn[:3, :3].T + turn[:3, 3], atol=1e-6)
    # nothing to grow on: left alone
    sheet = replace(shirt, faces=quads[:5], face_uvs=quads[:5])
    assert add(sheet, rest, marks, Trim(neck="crew", cuffs=0.05, hem=0.05)).faces == quads[:5]
    print("trims.py self-tests passed")
