"""Geometric clipping fixes between the body and the garment layers.

The cloth simulation (mhclo.settle) is short and soft: it leaves some
clipping on low-poly garments, on garments started inside the layer under
them, and where the modelled garment doesn't match the posed body. These
helpers fix what's left with plain geometry:

- push_out: garment vertices inside (or too close to) the body / the layers
  under them move out along the collider's smooth outward normal, the
  displacement smoothed over the garment so hems and waistbands don't kink.
- tuck_top / taper_into_shoes: a tucked top goes inside the trousers, trouser
  cuffs inside the boots.
- project_onto_surface: rigid accessories (belt, tie) onto the settled cloth.
- hide_covered_360 / hide_body_under (Blender): faces of inner layers / skin
  fully covered by an outer garment are deleted, in every direction (not
  just toward the camera), so nothing pokes through in the 3D viewer.

The numpy functions run anywhere (scipy's cKDTree when present, else a
brute-force fallback); Blender modules are imported only inside the
Blender-only functions.
"""
from typing import List, Optional, Sequence, Tuple

import numpy as np

try:  # the renderer image has scipy; plain numpy works too (slower)
    from scipy.spatial import cKDTree as _cKDTree
except Exception:  # pragma: no cover - depends on the host
    _cKDTree = None


# ------------------------------------------------------------------ geometry

def _tris(faces) -> np.ndarray:
    """(m, 3) int triangles from triangles, or a list of quads / n-gons (fan)."""
    if isinstance(faces, np.ndarray) and faces.ndim == 2 and faces.shape[1] == 3:
        return faces.astype(np.int64, copy=False)
    out = []
    for f in faces:
        f = list(f)
        for i in range(1, len(f) - 1):
            out.append((f[0], f[i], f[i + 1]))
    return np.asarray(out, dtype=np.int64).reshape(-1, 3)


def _normalize(v: np.ndarray, eps: float = 1e-12) -> np.ndarray:
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    return v / np.maximum(n, eps)


def _smoothstep(t):
    t = np.clip(t, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def vertex_normals(verts: np.ndarray, faces: np.ndarray) -> np.ndarray:
    """Area-weighted smooth vertex normals (zero for unused vertices)."""
    f = _tris(faces)
    vn = np.zeros((len(verts), 3))
    if len(f):
        fn = np.cross(verts[f[:, 1]] - verts[f[:, 0]], verts[f[:, 2]] - verts[f[:, 0]])
        for j in range(3):
            np.add.at(vn, f[:, j], fn)
    return _normalize(vn)


def _weld(verts: np.ndarray, idx: np.ndarray, tol: float = 1e-5) -> Tuple[np.ndarray, int]:
    """Canonical id of each vertex in `idx` (vertices at the same spot - seams
    modelled as two edges - share one), and the number of ids."""
    key = np.round(verts[idx] / tol).astype(np.int64)
    _, inv = np.unique(key, axis=0, return_inverse=True)
    inv = inv.ravel()
    return inv, int(inv.max()) + 1 if len(inv) else 0


def _components(n: int, edges: np.ndarray) -> np.ndarray:
    """Connected component label per node."""
    if n == 0:
        return np.zeros(0, np.int64)
    if len(edges) == 0:
        return np.arange(n)
    try:
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        return connected_components(coo_matrix((np.ones(len(edges)), (edges[:, 0], edges[:, 1])),
                                               shape=(n, n)), directed=False)[1]
    except Exception:
        lab = np.arange(n)
        a, b = edges[:, 0], edges[:, 1]
        while True:
            old = lab.copy()
            m = np.minimum(lab[a], lab[b])
            np.minimum.at(lab, a, m)
            np.minimum.at(lab, b, m)
            lab = lab[lab]  # pointer jumping
            if np.array_equal(lab, old):
                break
        return np.unique(lab, return_inverse=True)[1].ravel()


def _edges(tris: np.ndarray) -> np.ndarray:
    e = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])
    e = e[e[:, 0] != e[:, 1]]
    return np.unique(np.sort(e, axis=1), axis=0)


class _KNN:
    """k nearest points (scipy cKDTree, else chunked brute force)."""

    def __init__(self, pts: np.ndarray):
        self.pts = np.asarray(pts, float)
        self.tree = _cKDTree(self.pts) if _cKDTree is not None and len(self.pts) else None

    def query(self, q: np.ndarray, k: int = 1) -> Tuple[np.ndarray, np.ndarray]:
        q = np.asarray(q, float).reshape(-1, 3)
        k = max(1, min(k, len(self.pts)))
        if self.tree is not None:
            d, i = self.tree.query(q, k=k)
            return d.reshape(len(q), k), i.reshape(len(q), k)
        d_out = np.empty((len(q), k))
        i_out = np.empty((len(q), k), np.int64)
        step = max(1, 4_000_000 // max(len(self.pts), 1))
        p2 = (self.pts ** 2).sum(axis=1)
        for s in range(0, len(q), step):
            qq = q[s:s + step]
            d2 = (qq ** 2).sum(axis=1)[:, None] - 2 * qq @ self.pts.T + p2[None]
            if k < len(self.pts):
                part = np.argpartition(d2, k - 1, axis=1)[:, :k]
            else:
                part = np.broadcast_to(np.arange(len(self.pts)), d2.shape).copy()
            dd = np.take_along_axis(d2, part, axis=1)
            o = np.argsort(dd, axis=1)
            i_out[s:s + step] = np.take_along_axis(part, o, axis=1)
            d_out[s:s + step] = np.sqrt(np.maximum(np.take_along_axis(dd, o, axis=1), 0))
        return d_out, i_out


def _closest_on_tris(p, a, b, c):
    """Closest point on triangles (a, b, c) to points p (all (..., 3)), as
    barycentric (u, v, w) (Ericson, Real-Time Collision Detection 5.1.5)."""
    ab, ac, ap = b - a, c - a, p - a
    d1, d2 = (ab * ap).sum(-1), (ac * ap).sum(-1)
    bp = p - b
    d3, d4 = (ab * bp).sum(-1), (ac * bp).sum(-1)
    cp = p - c
    d5, d6 = (ab * cp).sum(-1), (ac * cp).sum(-1)
    vc = d1 * d4 - d3 * d2
    vb = d5 * d2 - d1 * d6
    va = d3 * d6 - d5 * d4
    with np.errstate(divide="ignore", invalid="ignore"):
        den = va + vb + vc
        den = np.where(np.abs(den) < 1e-30, 1e-30, den)
        v = vb / den
        w = vc / den
        u = 1.0 - v - w
        done = np.zeros(d1.shape, bool)

        def put(mask, uu, vv, ww):
            nonlocal u, v, w, done
            m = mask & ~done
            u = np.where(m, uu, u)
            v = np.where(m, vv, v)
            w = np.where(m, ww, w)
            done = done | m

        def safe(n, d):
            return np.clip(np.where(np.abs(d) < 1e-30, 0.0, n / np.where(np.abs(d) < 1e-30, 1.0, d)), 0, 1)

        put((d1 <= 0) & (d2 <= 0), 1.0, 0.0, 0.0)                       # vertex a
        put((d3 >= 0) & (d4 <= d3), 0.0, 1.0, 0.0)                      # vertex b
        t = safe(d1, d1 - d3)
        put((vc <= 0) & (d1 >= 0) & (d3 <= 0), 1 - t, t, 0.0)            # edge ab
        put((d6 >= 0) & (d5 <= d6), 0.0, 0.0, 1.0)                      # vertex c
        t = safe(d2, d2 - d6)
        put((vb <= 0) & (d2 >= 0) & (d6 <= 0), 1 - t, 0.0, t)            # edge ac
        t = safe(d4 - d3, (d4 - d3) + (d5 - d6))
        put((va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0), 0.0, 1 - t, t)  # edge bc
    return np.stack([u, v, w], axis=-1)


class Surface:
    """A triangle mesh to query closest points / signed distances on."""

    K_CENTROIDS = 12

    def __init__(self, verts: np.ndarray, faces):
        self.v = np.asarray(verts, float)
        self.f = _tris(faces)
        self.f = self.f[(self.f < len(self.v)).all(axis=1)]
        self.vn = vertex_normals(self.v, self.f)
        fn = np.cross(self.v[self.f[:, 1]] - self.v[self.f[:, 0]], self.v[self.f[:, 2]] - self.v[self.f[:, 0]])
        self.fn = _normalize(fn)
        self.cent = self.v[self.f].mean(axis=1)
        self.knn_c = _KNN(self.cent)
        used = np.unique(self.f)
        self.used = used
        self.knn_v = _KNN(self.v[used])
        # faces round each vertex (padded with -1): big triangles whose centroid
        # is far still get found through their corners
        order = np.argsort(self.f.ravel(), kind="stable")
        vid = self.f.ravel()[order]
        fid = order // 3
        counts = np.bincount(vid, minlength=len(self.v))
        cap = int(min(max(counts.max() if len(counts) else 1, 1), 16))
        start = np.concatenate([[0], np.cumsum(counts)[:-1]])
        rank = np.arange(len(vid)) - start[vid]
        keep = rank < cap
        self.ring = np.full((len(self.v), cap), -1, np.int64)
        self.ring[vid[keep], rank[keep]] = fid[keep]

    def closest(self, q: np.ndarray, chunk: int = 8192):
        """(closest points, distances, smooth outward normals there, face ids)."""
        q = np.asarray(q, float).reshape(-1, 3)
        n = len(q)
        cl, dist, nrm, fid = np.zeros((n, 3)), np.full(n, np.inf), np.zeros((n, 3)), np.zeros(n, np.int64)
        if n == 0 or len(self.f) == 0:
            return cl, dist, nrm, fid
        for s in range(0, n, chunk):
            p = q[s:s + chunk]
            _, ci = self.knn_c.query(p, self.K_CENTROIDS)
            _, vi = self.knn_v.query(p, 1)
            ring = self.ring[self.used[vi[:, 0]]]
            cand = np.concatenate([ci, ring], axis=1)
            valid = cand >= 0
            cand = np.where(valid, cand, 0)
            tri = self.f[cand]                               # (m, k, 3)
            a, b, c = self.v[tri[..., 0]], self.v[tri[..., 1]], self.v[tri[..., 2]]
            pp = p[:, None, :]
            bc = _closest_on_tris(pp, a, b, c)
            pt = bc[..., :1] * a + bc[..., 1:2] * b + bc[..., 2:] * c
            d = np.linalg.norm(pt - pp, axis=-1)
            d = np.where(valid, d, np.inf)
            j = np.argmin(d, axis=1)
            r = np.arange(len(p))
            best, bbc, bt = cand[r, j], bc[r, j], tri[r, j]
            cl[s:s + chunk] = pt[r, j]
            dist[s:s + chunk] = d[r, j]
            fid[s:s + chunk] = best
            sm = (bbc[:, :, None] * self.vn[bt]).sum(axis=1)
            bad = np.linalg.norm(sm, axis=1) < 1e-9
            sm[bad] = self.fn[best[bad]]
            nrm[s:s + chunk] = _normalize(sm)
        return cl, dist, nrm, fid

    def signed(self, q: np.ndarray):
        """(signed distances (+ outside), closest points, outward normals)."""
        cl, d, n, _ = self.closest(q)
        return ((np.asarray(q, float).reshape(-1, 3) - cl) * n).sum(axis=1), cl, n


def _as_surface(m) -> "Surface":
    if isinstance(m, Surface):
        return m
    if hasattr(m, "data") and hasattr(m, "matrix_world"):  # a Blender object
        return Surface(*extract_mesh(m))
    v, f = m
    return Surface(v, f)


# ------------------------------------------------------------------ blender io

def extract_mesh(obj) -> Tuple[np.ndarray, np.ndarray]:
    """World-space triangles (verts (n, 3), faces (m, 3)) of a Blender mesh
    object, modifiers applied."""
    import bpy
    depsgraph = bpy.context.evaluated_depsgraph_get()
    ev = obj.evaluated_get(depsgraph)
    mesh = ev.to_mesh()
    try:
        mesh.calc_loop_triangles()
        n = len(mesh.vertices)
        co = np.zeros(n * 3)
        mesh.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        tri = np.zeros(len(mesh.loop_triangles) * 3, np.int64)
        mesh.loop_triangles.foreach_get("vertices", tri)
        m = np.array(obj.matrix_world)
        co = co @ m[:3, :3].T + m[:3, 3]
        return co, tri.reshape(-1, 3)
    finally:
        ev.to_mesh_clear()


# ------------------------------------------------------------------ push out

def push_out(verts: np.ndarray, faces, collider_meshes: list, margin: float = 0.004,
             capture_radius: float = 0.025, smooth_iters: int = 3, max_push: float = 0.035) -> np.ndarray:
    """Garment vertices moved out of the colliders (body first, then the
    layers under the garment, as (verts, faces) / Surface / Blender object).

    Only vertices used by `faces` move. Small loose parts (< 20% of the
    biggest: buttons, flaps) move rigidly with the nearest main-cloth vertex.
    A vertex is pushed when it is within `capture_radius` of a collider,
    closer than `margin` on the outside (or inside), and faces the same way
    as the collider there (dot of the normals > 0; always when inside the
    first collider - the body): along the collider's smooth outward normal
    by min(margin - signed distance, max_push). The displacement is then
    smoothed over the garment (`smooth_iters` Laplacian rounds), never
    letting a pushed vertex fall back under its margin."""
    v = np.array(verts, dtype=float, copy=True)
    f = _tris(faces)
    if len(f) == 0 or not collider_meshes:
        return v
    f = f[(f < len(v)).all(axis=1)]
    active = np.unique(f)
    canon, nc = _weld(v, active)
    cid = np.full(len(v), -1, np.int64)
    cid[active] = canon
    pc = np.zeros((nc, 3))
    pc[canon] = v[active]
    ctris = cid[f]
    edges = _edges(ctris)
    part = _components(nc, edges)
    sizes = np.bincount(part)
    main = sizes[part] >= 0.2 * sizes.max()
    main_idx = np.flatnonzero(main)
    ng = vertex_normals(pc, ctris)

    delta = np.zeros((nc, 3))
    constraints = []  # (node ids, closest points, normals, target signed distance)
    for ci, m in enumerate(collider_meshes):
        surf = _as_surface(m)
        if len(surf.f) == 0:
            continue
        q = pc[main_idx] + delta[main_idx]
        cl, dist, nout, _ = surf.closest(q)
        sd = ((q - cl) * nout).sum(axis=1)
        cap = dist < capture_radius
        if ci == 0:  # anything inside the body is wrong, a bit deeper than the capture too
            cap |= (sd < 0) & (dist < max(capture_radius, 2 * max_push))
        agree = (ng[main_idx] * nout).sum(axis=1)
        near = cap & (np.abs(sd) < capture_radius)
        if near.any() and agree[near].sum() < 0:  # garment modelled with inward normals
            agree = -agree
        # Full push-out whenever actually penetrating (sd < 0, e.g. over an angled
        # inner shirt pocket); smooth agreement ramp only when already outside.
        w_agree = np.where(sd < 0, 1.0, _smoothstep(agree / 0.35))
        ok = cap & (sd < margin) & (w_agree > 1e-3)
        if not ok.any():
            continue
        need = np.clip(margin - sd[ok], 0.0, max_push) * w_agree[ok]
        ids = main_idx[ok]
        delta[ids] += need[:, None] * nout[ok]
        constraints.append((ids, cl[ok], nout[ok], np.minimum(margin, sd[ok] + need)))

    def enforce():
        for ids, cl, n, tgt in constraints:
            s = ((pc[ids] + delta[ids] - cl) * n).sum(axis=1)
            lack = np.maximum(tgt - s, 0.0)
            delta[ids] += lack[:, None] * n

    if constraints and smooth_iters > 0 and len(edges):
        em = edges[main[edges[:, 0]] & main[edges[:, 1]]]
        deg = np.bincount(em.ravel(), minlength=nc).astype(float)
        has = deg > 0
        # Keep smoothing local to a few rings around actual collisions so
        # non-colliding regions of the garment don't puff outward.
        touched = np.zeros(nc, dtype=bool)
        for ids, _, _, _ in constraints:
            touched[ids] = True
        local = touched.copy()
        for _ in range(min(smooth_iters + 1, 3)):
            nb = np.zeros(nc, dtype=bool)
            nb[em[:, 0]] |= local[em[:, 1]]
            nb[em[:, 1]] |= local[em[:, 0]]
            local |= nb
        smooth_mask = has & local
        for it in range(smooth_iters):
            acc = np.zeros((nc, 3))
            np.add.at(acc, em[:, 0], delta[em[:, 1]])
            np.add.at(acc, em[:, 1], delta[em[:, 0]])
            avg = acc[smooth_mask] / deg[smooth_mask, None]
            delta[smooth_mask] = 0.5 * delta[smooth_mask] + 0.5 * avg
            enforce()
            # Curvature-exact re-check on the penultimate iteration so the final
            # smoothing pass blends out any crease/armpit kinks cleanly.
            if smooth_iters >= 2 and it == smooth_iters - 2:
                for ci, m in enumerate(collider_meshes):
                    surf = _as_surface(m)
                    if len(surf.f) == 0:
                        continue
                    q = pc[main_idx] + delta[main_idx]
                    cl, dist, nout, _ = surf.closest(q)
                    sd = ((q - cl) * nout).sum(axis=1)
                    agree = (ng[main_idx] * nout).sum(axis=1)
                    cap = dist < capture_radius
                    if ci == 0:
                        cap |= (sd < 0) & (dist < max(capture_radius, 2 * max_push))
                    near = cap & (np.abs(sd) < capture_radius)
                    if near.any() and agree[near].sum() < 0:
                        agree = -agree
                    w_agree = np.where(sd < 0, 1.0, _smoothstep(agree / 0.35))
                    ok = cap & (sd < margin) & (w_agree > 1e-3)
                    if ok.any():
                        ids = main_idx[ok]
                        need = np.clip(margin - sd[ok], 0.0, max_push) * w_agree[ok]
                        delta[ids] += need[:, None] * nout[ok]
    elif constraints:
        enforce()

    loose = ~main
    if loose.any() and main.any():
        knn = _KNN(pc[main_idx])
        k_interp = min(8, len(main_idx))
        for i in np.unique(part[loose]):
            sel = np.flatnonzero(part == i)
            span = float(np.linalg.norm(pc[sel].max(axis=0) - pc[sel].min(axis=0)))
            if span < 0.035:
                # compact hardware (buttons, studs): move rigidly so they never stretch
                _, j = knn.query(pc[sel].mean(axis=0), 1)
                delta[sel] = delta[main_idx[j[0, 0]]]
            else:
                # wide attached pieces (pocket flaps, collars, cuffs): smoothly follow
                # the main cloth directly behind every point so they stay parallel without clipping
                d_k, j_k = knn.query(pc[sel], k_interp)
                w_k = 1.0 / ((d_k + 0.005) ** 2)
                w_k /= w_k.sum(axis=1, keepdims=True)
                delta[sel] = (delta[main_idx[j_k]] * w_k[:, :, None]).sum(axis=1)
    v[active] += delta[canon]
    return v


def tailor_fit(verts: np.ndarray, faces, body_surface, target_gap: float = 0.005,
               strength: float = 0.4, max_pull: float = 0.022,
               max_dist: float = 0.065, smooth_iters: int = 3) -> np.ndarray:
    """Subtly slim down boxy MakeHuman garments toward the body silhouette
    before `push_out`: pulls main-cloth vertices sitting farther than
    `target_gap` from `body_surface` (within `max_dist`, facing the same way)
    gently inward along the body normal, smoothing the displacement and
    carrying attached hardware/pocket flaps rigidly or smoothly along."""
    v = np.array(verts, dtype=float, copy=True)
    if strength <= 1e-4:
        return v
    f = _tris(faces)
    if len(f) == 0:
        return v
    f = f[(f < len(v)).all(axis=1)]
    if len(f) == 0:
        return v
    surf = _as_surface(body_surface)
    if len(surf.f) == 0:
        return v

    active = np.unique(f)
    canon, nc = _weld(v, active)
    cid = np.full(len(v), -1, np.int64)
    cid[active] = canon
    pc = np.zeros((nc, 3))
    pc[canon] = v[active]
    ctris = cid[f]
    edges = _edges(ctris)
    part = _components(nc, edges)
    sizes = np.bincount(part)
    main = sizes[part] >= 0.2 * sizes.max()
    main_idx = np.flatnonzero(main)
    if len(main_idx) == 0:
        return v
    ng = vertex_normals(pc, ctris)

    cl, dist, nout, _ = surf.closest(pc[main_idx])
    sd = ((pc[main_idx] - cl) * nout).sum(axis=1)
    agree = (ng[main_idx] * nout).sum(axis=1)
    near = dist < max_dist
    if near.any() and agree[near].sum() < 0:
        agree = -agree
    # Only slim outer-facing cloth within max_dist; fade cleanly near max_dist
    # so hanging hems, collars, and flared sections stay untouched.
    w_dir = _smoothstep((agree - 0.25) / 0.45)
    w_dist = 1.0 - _smoothstep((sd - 0.55 * max_dist) / (0.45 * max_dist))
    excess = np.maximum(sd - target_gap, 0.0)
    pull = np.minimum(excess * strength, max_pull) * w_dir * w_dist
    pull = np.where((sd > target_gap) & (dist < max_dist), pull, 0.0)

    delta = np.zeros((nc, 3))
    delta[main_idx] = -pull[:, None] * nout

    if smooth_iters > 0 and len(edges):
        em = edges[main[edges[:, 0]] & main[edges[:, 1]]]
        deg = np.bincount(em.ravel(), minlength=nc).astype(float)
        has = deg > 0
        for _ in range(smooth_iters):
            acc = np.zeros((nc, 3))
            np.add.at(acc, em[:, 0], delta[em[:, 1]])
            np.add.at(acc, em[:, 1], delta[em[:, 0]])
            delta[has] = 0.5 * delta[has] + 0.5 * (acc[has] / deg[has, None])

    loose = ~main
    if loose.any():
        knn = _KNN(pc[main_idx])
        k_interp = min(8, len(main_idx))
        for i in np.unique(part[loose]):
            sel = np.flatnonzero(part == i)
            span = float(np.linalg.norm(pc[sel].max(axis=0) - pc[sel].min(axis=0)))
            if span < 0.035:
                _, j = knn.query(pc[sel].mean(axis=0), 1)
                delta[sel] = delta[main_idx[j[0, 0]]]
            else:
                d_k, j_k = knn.query(pc[sel], k_interp)
                w_k = 1.0 / ((d_k + 0.005) ** 2)
                w_k /= w_k.sum(axis=1, keepdims=True)
                delta[sel] = (delta[main_idx[j_k]] * w_k[:, :, None]).sum(axis=1)

    v[active] += delta[canon]
    return v


# ------------------------------------------------------------------ tucking

def _boundary_loops(tris: np.ndarray):
    """Open-boundary loops as arrays of vertex ids (edges used by one face)."""
    e = np.sort(np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]]), axis=1)
    e = e[e[:, 0] != e[:, 1]]
    if len(e) == 0:
        return [], np.zeros((0, 2), np.int64)
    u, cnt = np.unique(e, axis=0, return_counts=True)
    be = u[cnt == 1]
    if len(be) == 0:
        return [], be
    nodes, inv = np.unique(be.ravel(), return_inverse=True)
    lab = _components(len(nodes), inv.reshape(-1, 2))
    loops = []
    for i in np.unique(lab):
        sel = lab[inv.reshape(-1, 2)[:, 0]] == i
        loops.append(be[sel])
    return loops, be


def tuck_top(verts: np.ndarray, faces, waist_z: float, body_verts: np.ndarray,
             body_faces, gap: float = 0.001, return_mask: bool = False):
    """A top tucked into the trousers: faces of the torso part entirely
    below `waist_z - 0.04` go (shirt tails would bulge through the
    trousers) and the band [waist_z - 0.01, waist_z + 0.035] is pulled onto
    the body (+ `gap`), fully flat by `waist_z - 0.01` (right above the belt
    line so the waistband and belt sit crisp and dominant), not at all at the
    top. Sleeves hanging past the waist stay: the torso part is the region
    connected to the hem (the largest open loop under the waist). Vertex
    indices are unchanged: returns (new verts, kept faces) or
    (new verts, kept faces, keep_mask)."""
    v = np.array(verts, dtype=float, copy=True)
    f = _tris(faces)
    in_bounds = (f < len(v)).all(axis=1)
    f = f[in_bounds]
    cut_z = waist_z - 0.04
    taper_lo, hi = waist_z - 0.01, waist_z + 0.035
    if len(f) == 0:
        return (v, f, np.ones(len(f), bool)) if return_mask else (v, f)
    low_f = (v[f][:, :, 2] < hi).any(axis=1)          # faces touching the band or below
    if not low_f.any():
        return (v, f, np.ones(len(f), bool)) if return_mask else (v, f)
    sub = f[low_f]
    canon, nc = _weld(v, np.arange(len(v)))
    part = _components(nc, _edges(canon[sub]))
    used = np.zeros(nc, bool)
    used[canon[sub].ravel()] = True
    # the hem: the longest open loop lying under the waist
    loops, _ = _boundary_loops(canon[f])
    hem, best = None, 0.0
    pcan = np.zeros((nc, 3))
    pcan[canon] = v
    for lp in loops:
        z = pcan[lp.ravel(), 2]
        if z.mean() >= waist_z:
            continue
        per = np.linalg.norm(pcan[lp[:, 0]] - pcan[lp[:, 1]], axis=1).sum()
        if per > best:
            hem, best = lp, per
    if hem is not None:
        torso_parts = np.unique(part[hem.ravel()][used[hem.ravel()]])
    else:  # closed mesh: pick only central torso components (not hanging sleeve cuffs)
        cands = [p for p in np.unique(part[used])
                 if abs(pcan[used & (part == p), 0].mean()) < 0.12]
        if not cands:
            return (v, f, np.ones(len(f), bool)) if return_mask else (v, f)
        torso_parts = np.array(cands)
    torso = np.isin(part, torso_parts) & used          # per canonical vertex
    tv = torso[canon]                                   # per vertex
    drop = (v[f][:, :, 2] < cut_z).all(axis=1) & tv[f].all(axis=1)
    keep_mask = ~drop
    kept = f[keep_mask]
    act = np.zeros(len(v), bool)
    act[kept.ravel()] = True
    pull = np.flatnonzero(tv & act & (v[:, 2] < hi))
    if len(pull):
        surf = Surface(body_verts, body_faces)
        cl, _, n, _ = surf.closest(v[pull])
        target = cl + gap * n
        t = _smoothstep((hi - v[pull, 2]) / (hi - taper_lo))
        v[pull] += t[:, None] * (target - v[pull])
    return (v, kept, keep_mask) if return_mask else (v, kept)


def taper_into_shoes(verts: np.ndarray, faces, shoe_verts: np.ndarray, body_verts: np.ndarray,
                     body_faces, gap: float = 0.0005, above: float = 0.05,
                     return_mask: bool = False):
    """Trousers worn into boots: faces entirely below `shoe_top - 0.03` are
    dropped (like tucked shirt tails) and vertices below `shoe_top + above`
    are pulled tightly onto the leg (+ `gap`) so cuffs vanish cleanly inside
    the boot shaft with zero jagged edge sticking out."""
    v = np.array(verts, dtype=float, copy=True)
    f = _tris(faces)
    f = f[(f < len(v)).all(axis=1)]
    if len(f) == 0 or len(shoe_verts) == 0:
        return (v, f, np.ones(len(f), bool)) if return_mask else v
    top = float(np.asarray(shoe_verts)[:, 2].max())
    keep_mask = ~(v[f][:, :, 2] < top - 0.045).all(axis=1)
    kept = f[keep_mask] if return_mask else f
    act = np.zeros(len(v), bool)
    if len(kept):
        act[kept.ravel()] = True
    sel = np.flatnonzero(act & (v[:, 2] < top + above))
    if len(sel):
        surf = Surface(body_verts, body_faces)
        cl, _, n, _ = surf.closest(v[sel])
        target = cl + gap * n
        t = _smoothstep((top + above - v[sel, 2]) / above)
        v[sel] += t[:, None] * (target - v[sel])
    return (v, kept, keep_mask) if return_mask else v


def project_onto_surface(verts: np.ndarray, target_obj, gap: float = 0.004, max_dist: float = 0.05,
                         faces=None, thickness_radius: float = 0.012) -> np.ndarray:
    """A rigid accessory (belt over the settled trousers, tie over the shirt)
    onto `target_obj` (Blender object, (verts, faces) or Surface): its side
    facing the target ends `gap` out along the target's outward normal. The
    shift of each vertex is set by the closest-to-target vertex within
    `thickness_radius` (so a tie's front moves with its back: thickness
    kept). Vertices farther than `max_dist` stay (free-hanging parts), with
    a smooth fade from max_dist / 2. `faces` (optional) limits the move to
    used vertices."""
    v = np.array(verts, dtype=float, copy=True)
    if len(v) == 0:
        return v
    surf = _as_surface(target_obj)
    if len(surf.f) == 0:
        return v
    idx = np.arange(len(v)) if faces is None else np.unique(_tris(faces))
    idx = idx[idx < len(v)]
    p = v[idx]
    sd, cl, n = surf.signed(p)
    dist = np.linalg.norm(p - cl, axis=1)
    # the innermost signed distance nearby: the part's side facing the target
    k = min(len(p), 24)
    d_nb, i_nb = _KNN(p).query(p, k)
    sd_nb = np.where(d_nb <= thickness_radius, sd[i_nb], np.inf)
    inner = np.minimum(sd_nb.min(axis=1), sd)
    shift = gap - inner
    w = 1.0 - _smoothstep((dist - 0.5 * max_dist) / (0.5 * max_dist))
    w[dist > max_dist] = 0.0
    v[idx] = p + (w * shift)[:, None] * n
    return v


def project_tie_onto_front(verts: np.ndarray, target_obj, gap: float = 0.004,
                           faces=None, knot_height: float = 0.075) -> np.ndarray:
    """Place a tie or bow-tie cleanly in front of a shirt without letting
    angled shirt collar flaps twist the sculpted knot:
    - Computes required forward (-Y) clearance per vertex only against
      front-facing shirt surfaces (within a narrow XZ neighbourhood).
    - The knot (top `knot_height` m of the tie) shifts rigidly as ONE piece
      by its required forward clearance so its 3D shape stays untouched.
    - The blade below shifts smoothly along -Y with 1D smoothing along Z."""
    v = np.array(verts, dtype=float, copy=True)
    if len(v) == 0:
        return v
    surf = _as_surface(target_obj)
    if len(surf.f) == 0:
        return v
    idx = np.arange(len(v)) if faces is None else np.unique(_tris(faces))
    idx = idx[idx < len(v)]
    if len(idx) == 0:
        return v

    # Only compare against front-facing vertices of the shirt (skip back panel and sideways collar folds)
    front_v = surf.v[surf.vn[:, 1] < -0.25]
    if len(front_v) < 8:
        front_v = surf.v
    p = v[idx]
    # Find frontmost shirt surface (minimum Y in Anny's -Y-forward coords) near each tie vertex's (x, z)
    xz_shirt = np.column_stack([front_v[:, 0], np.zeros(len(front_v)), front_v[:, 2]])
    xz_tie = np.column_stack([p[:, 0], np.zeros(len(p)), p[:, 2]])
    k = min(12, len(front_v))
    d_xz, j_xz = _KNN(xz_shirt).query(xz_tie, k)
    near_mask = d_xz < 0.022
    shirt_y = np.where(near_mask, front_v[j_xz, 1], np.inf).min(axis=1)
    has_shirt = np.isfinite(shirt_y)
    # In Anny, front is -Y, so smaller Y is further in front.
    # For each tie vertex, we want its back side (max Y locally) <= shirt_y - gap.
    k_loc = min(20, len(p))
    d_loc, j_loc = _KNN(p).query(p, k_loc)
    back_y = np.where(d_loc <= 0.015, p[j_loc, 1], -np.inf).max(axis=1)
    # required shift along -Y (positive value means move further forward in -Y)
    req_fwd = np.where(has_shirt, np.maximum(0.0, back_y - (shirt_y - gap)), 0.0)
    req_fwd = np.clip(req_fwd, 0.0, 0.035)

    z = p[:, 2]
    z_top = float(z.max())
    knot_mask = z >= (z_top - knot_height)
    shift = np.zeros(len(p), dtype=float)
    if knot_mask.any():
        # rigid forward shift for the whole knot (95th percentile avoids single outlier vertex)
        knot_shift = float(np.percentile(req_fwd[knot_mask], 95))
        shift[knot_mask] = knot_shift
    else:
        knot_shift = 0.0

    # Smooth 1D profile along Z for the blade so it drapes cleanly over the placket
    blade_mask = ~knot_mask
    if blade_mask.any():
        zs = z[blade_mask]
        rf = req_fwd[blade_mask]
        # Gaussian-weighted smooth along Z (sigma = 2.5 cm)
        dz = zs[:, None] - zs[None, :]
        w_z = np.exp(-0.5 * (dz / 0.025) ** 2)
        sm = (w_z @ rf) / np.maximum(w_z.sum(axis=1), 1e-8)
        # ensure blade doesn't fall back behind shirt and connects smoothly to knot
        sm = np.maximum(sm, rf)
        t_join = _smoothstep((zs - (z_top - knot_height - 0.03)) / 0.03)
        shift[blade_mask] = (1.0 - t_join) * sm + t_join * np.maximum(sm, knot_shift)

    v[idx, 1] -= shift  # -Y is forward in Anny
    return v


# ------------------------------------------------------------------ hiding (blender)

def smooth_joint_pinches(verts: np.ndarray, rest_verts: np.ndarray, faces,
                         iters: int = 5, threshold: float = 0.90) -> np.ndarray:
    """Smooth out LBS skinning sawtooth folds at pinched joints (armpits,
    bent elbows, knees) without touching crisp tailored edges (lapels,
    collars, pocket flaps, hems): only vertices whose incident edges
    compressed below `threshold` of their rest-pose length are smoothed."""
    v = np.array(verts, dtype=float, copy=True)
    f = _tris(faces)
    f = f[(f < len(v)).all(axis=1)]
    if len(f) == 0 or len(rest_verts) != len(v):
        return v
    active = np.unique(f)
    canon, nc = _weld(v, active)
    cid = np.full(len(v), -1, np.int64)
    cid[active] = canon
    pc = np.zeros((nc, 3))
    pc[canon] = v[active]
    pr = np.zeros((nc, 3))
    pr[canon] = rest_verts[active]
    edges = _edges(cid[f])
    if len(edges) == 0:
        return v
    l_rest = np.linalg.norm(pr[edges[:, 0]] - pr[edges[:, 1]], axis=1)
    l_pose = np.linalg.norm(pc[edges[:, 0]] - pc[edges[:, 1]], axis=1)
    ratio = l_pose / np.maximum(l_rest, 1e-6)
    # per-vertex minimum incident edge compression ratio
    min_r = np.ones(nc, dtype=float)
    np.minimum.at(min_r, edges[:, 0], ratio)
    np.minimum.at(min_r, edges[:, 1], ratio)
    # smooth weight: 0 where uncompressed (>= threshold), ramping to 0.7 where compressed <= 0.65
    w = 0.7 * _smoothstep((threshold - min_r) / max(threshold - 0.65, 1e-6))
    if w.max() < 1e-3:
        return v
    # propagate two rings outward softly so the armpit crease blends seamlessly
    deg = np.bincount(edges.ravel(), minlength=nc).astype(float)
    has = deg > 0
    for decay in (0.65, 0.45):
        w_nb = np.zeros(nc, dtype=float)
        np.maximum.at(w_nb, edges[:, 0], w[edges[:, 1]])
        np.maximum.at(w_nb, edges[:, 1], w[edges[:, 0]])
        w = np.maximum(w, decay * w_nb)
    # keep open boundary vertices (hems, cuffs, lapels) untouched
    _, be = _boundary_loops(cid[f])
    if len(be):
        w[be.ravel()] = 0.0
    for _ in range(iters):
        acc = np.zeros((nc, 3))
        np.add.at(acc, edges[:, 0], pc[edges[:, 1]])
        np.add.at(acc, edges[:, 1], pc[edges[:, 0]])
        avg = acc[has] / deg[has, None]
        pc[has] = pc[has] + w[has, None] * (avg - pc[has])
    v[active] = pc[canon]
    return v


def _open_border(verts: np.ndarray, tris: np.ndarray, margin: float, min_loop_perim: float = 0.12):
    """mathutils KDTree over points sampled along real open boundaries
    (collars, wrists, ankles, hems, open jacket fronts — ignoring tiny internal
    slits like chest pockets and buttonholes with perimeter < `min_loop_perim`)."""
    from mathutils.kdtree import KDTree
    if len(tris) == 0 or margin <= 0:
        return None
    canon, nc = _weld(verts, np.arange(len(verts)), tol=1e-4)
    pc = np.zeros((nc, 3))
    pc[canon] = verts
    loops, _ = _boundary_loops(canon[tris])
    kept_edges = []
    for lp in loops:
        perim = float(np.linalg.norm(pc[lp[:, 0]] - pc[lp[:, 1]], axis=1).sum())
        if perim >= min_loop_perim:
            kept_edges.append(lp)
    if not kept_edges:
        return None
    be = np.concatenate(kept_edges, axis=0)
    step = max(margin / 3.0, 1e-4)
    pts = []
    for a, b in be:
        pa, pb = pc[a], pc[b]
        m = int(np.ceil(np.linalg.norm(pb - pa) / step)) + 1
        t = np.linspace(0, 1, m + 1)[:, None]
        pts.append(pa + t * (pb - pa))
    pts = np.concatenate(pts)
    kd = KDTree(len(pts))
    for i, p in enumerate(pts):
        kd.insert(p.tolist(), i)
    kd.balance()
    return kd


def _outer_data(objs, border: float):
    from mathutils.bvhtree import BVHTree
    out = []
    for o in objs:
        v, f = extract_mesh(o)
        if len(f) == 0:
            out.append(None)
            continue
        out.append((BVHTree.FromPolygons(v.tolist(), f.tolist()), _open_border(v, f, border)))
    return out


def _hide_under(inner, outers, front: float, poke: float, border: float, min_dot: float,
                is_body: bool = False) -> int:
    """Delete faces of `inner` whose vertices are all covered by an outer
    layer (`outers` from _outer_data). Returns the number of faces deleted."""
    import bmesh
    outers = [d for d in outers if d is not None]
    if not outers:
        return 0
    bm = bmesh.new()
    bm.from_mesh(inner.data)
    bm.normal_update()
    mw = inner.matrix_world
    m3 = mw.to_3x3()

    def hit(tree, kd, co, d, n, dist, guard_border: bool):
        loc, nrm, _, _ = tree.ray_cast(co, d, dist)
        if loc is None or nrm.dot(n) <= min_dot:
            return False
        if guard_border and kd is not None:
            d_border = kd.find(loc)[2]
            if d_border is not None and d_border < border:
                return False  # behind a collar / hem / lapel / cuff: deleting might show a hole
        return True

    covered = set()
    for v in bm.verts:
        n = m3 @ v.normal
        if n.length < 1e-9:
            continue
        n.normalize()
        co = mw @ v.co
        for tree, kd in outers:
            # For body skin, ALWAYS guard open borders (both +n and -n) so cuffs,
            # necklines, armholes, and shorts hems never leave holes in the mannequin.
            # For inner garments (e.g. shirt under blazer), don't guard -n poke-throughs.
            if hit(tree, kd, co, n, n, front, True) or hit(tree, kd, co, -n, n, poke, is_body):
                covered.add(v.index)
                break
    gone = [f for f in bm.faces if all(v.index in covered for v in f.verts)]
    gone_set = set(gone)
    if not is_body:
        # Also catch single bridging triangles (e.g. shirt chest-pocket lip or tie edge
        # poking through a lapel) whose face centre itself pokes out in front of an outer layer.
        for f in bm.faces:
            if f in gone_set or not any(v.index in covered for v in f.verts):
                continue
            fn = m3 @ f.normal
            if fn.length < 1e-9:
                continue
            fn.normalize()
            fc = mw @ f.calc_center_median()
            for tree, _ in outers:
                loc, nrm, _, _ = tree.ray_cast(fc, -fn, 0.015)
                if loc is not None and nrm.dot(fn) > 0.0:
                    gone.append(f)
                    gone_set.add(f)
                    break
        # Small loose hardware on an inner garment (e.g. shirt buttons under a closed
        # blazer/sweater): rim vertices face sideways so they miss the normal dot check.
        # If any vertex of a tiny (< 3 cm) component is covered, hide the whole button.
        if covered and len(bm.verts) > 0:
            vi, fi = extract_mesh(inner)
            if len(fi) > 0:
                edges_i = _edges(fi)
                parts_i = _components(len(vi), edges_i)
                sizes_i = np.bincount(parts_i)
                max_sz = sizes_i.max() if len(sizes_i) else 0
                hidden_parts = set()
                for pid in np.flatnonzero((sizes_i > 0) & (sizes_i < 0.05 * max_sz)):
                    p_verts = np.flatnonzero(parts_i == pid)
                    if len(p_verts) == 0:
                        continue
                    span = float(np.linalg.norm(vi[p_verts].max(axis=0) - vi[p_verts].min(axis=0)))
                    if span < 0.035 and any(int(idx) in covered for idx in p_verts):
                        hidden_parts.add(int(pid))
                if hidden_parts:
                    for f in bm.faces:
                        if f not in gone_set and all(int(parts_i[v.index]) in hidden_parts for v in f.verts):
                            gone.append(f)
    if gone:
        bmesh.ops.delete(bm, geom=gone, context="FACES")
        bm.to_mesh(inner.data)
        inner.data.update()
    bm.free()
    return len(gone)


def hide_covered_360(drawn_objects, front_margin: float = 0.022, poke_margin: float = 0.030,
                     open_border_margin: float = 0.008) -> None:
    """Faces of a garment entirely covered by a later (outer) one go, seen
    from any side: each inner vertex looks along its outward normal (within
    `front_margin`) and behind it (within `poke_margin`: it poked through)
    for an outer garment facing the same way (normal dot > 0.2, so the far
    side of a thin sleeve doesn't count). Hits within `open_border_margin`
    of an outer garment's open edge (collar, lapels, open front, hems)
    don't count, so no holes show there when turning the 3D model."""
    drawn = list(drawn_objects)
    if len(drawn) < 2:
        return
    data = _outer_data(drawn, open_border_margin)  # all before any deletion
    for i, inner in enumerate(drawn[:-1]):
        _hide_under(inner, data[i + 1:], front_margin, poke_margin, open_border_margin, 0.2, is_body=False)


def hide_body_under(body_obj, garment_objects, margin: float = 0.025, poke_margin: float = 0.012,
                    open_border_margin: float = 0.030) -> int:
    """Skin under opaque garments goes (like .mhclo delete_verts, but for any
    model and any body): body faces whose vertices all have a garment within
    `margin` along their outward normal (or within `poke_margin` behind:
    poking through), facing the same way (dot > 0.15), well away from the
    garments' open edges (necklines, cuffs, short sleeves, shorts/skirt hems)."""
    garments = list(garment_objects)
    if not garments:
        return 0
    return _hide_under(body_obj, _outer_data(garments, open_border_margin), margin, poke_margin,
                       open_border_margin, 0.15, is_body=True)


# ------------------------------------------------------------------ self-tests

def _uv_sphere(r: float, nu: int = 48, nv: int = 24, centre=(0, 0, 0)):
    th = np.linspace(0, np.pi, nv + 1)[1:-1]
    ph = np.linspace(0, 2 * np.pi, nu, endpoint=False)
    T, P = np.meshgrid(th, ph, indexing="ij")
    v = np.stack([np.sin(T) * np.cos(P), np.sin(T) * np.sin(P), np.cos(T)], -1).reshape(-1, 3)
    v = np.vstack([v, [[0, 0, 1], [0, 0, -1]]]) * r + np.asarray(centre, float)
    top, bot = len(v) - 2, len(v) - 1
    f = []
    for i in range(nv - 2):
        for j in range(nu):
            a, b = i * nu + j, i * nu + (j + 1) % nu
            c, d = a + nu, b + nu
            f += [(a, c, b), (b, c, d)]
    for j in range(nu):
        f.append((top, j, (j + 1) % nu))
        o = (nv - 2) * nu
        f.append((bot, o + (j + 1) % nu, o + j))
    return v, np.array(f)


def _tube(r: float, z0: float, z1: float, nu: int = 48, nz: int = 30, cx: float = 0.0, cy: float = 0.0):
    ph = np.linspace(0, 2 * np.pi, nu, endpoint=False)
    zs = np.linspace(z0, z1, nz)
    Z, P = np.meshgrid(zs, ph, indexing="ij")
    v = np.stack([cx + r * np.cos(P), cy + r * np.sin(P), Z], -1).reshape(-1, 3)
    f = []
    for i in range(nz - 1):
        for j in range(nu):
            a, b = i * nu + j, i * nu + (j + 1) % nu
            c, d = a + nu, b + nu
            f += [(a, b, d), (a, d, c)]  # outward normals
    return v, np.array(f)


def _self_test():
    import time
    rng = np.random.default_rng(0)
    print("scipy cKDTree:", _cKDTree is not None)

    # closest point vs brute-force sampling
    a, b, c = np.array([0, 0, 0.]), np.array([1, 0, 0.]), np.array([0, 1, 0.])
    p = rng.uniform(-1, 2, (200, 3))
    bc = _closest_on_tris(p, a, b, c)
    q = bc[:, :1] * a + bc[:, 1:2] * b + bc[:, 2:] * c
    s = rng.dirichlet([1, 1, 1], 20000)
    samp = s[:, :1] * a + s[:, 1:2] * b + s[:, 2:] * c
    brute = np.sqrt(((p[:, None] - samp[None]) ** 2).sum(-1)).min(1)
    assert np.all(np.linalg.norm(p - q, axis=1) <= brute + 1e-9), "closest point not closest"
    print("[ok] closest point on triangle")

    # 4a. sphere: a dented garment shell is pushed out of the body, smoothly
    bv, bf = _uv_sphere(0.10)
    gv, gf = _uv_sphere(0.105)
    gv = gv.copy()
    d = np.array([1.0, 0, 0])
    cosang = _normalize(gv) @ d
    dent = cosang > np.cos(np.radians(25))
    gv[dent] = _normalize(gv[dent]) * 0.080                     # 2 cm inside the body
    # a button: a small separate quad in the dent, 3 mm out from the cloth
    bc0 = d * 0.083
    btn = np.array([bc0 + [0, -0.004, -0.004], bc0 + [0, 0.004, -0.004],
                    bc0 + [0, 0.004, 0.004], bc0 + [0, -0.004, 0.004]])
    orphan = np.array([[0.0, 0.0, 0.0]])                        # unused vertex: must not move
    V = np.vstack([gv, btn, orphan])
    nb = len(gv)
    F = np.vstack([gf, [[nb, nb + 1, nb + 2], [nb, nb + 2, nb + 3]]])
    t0 = time.time()
    out = push_out(V, F, [(bv, bf)], margin=0.004, capture_radius=0.025, smooth_iters=3, max_push=0.035)
    dt = time.time() - t0
    body = Surface(bv, bf)
    sd, _, _ = body.signed(out[:nb])
    assert sd.min() >= 0.004 - 2e-4, f"still inside/too close: {sd.min():.5f}"
    assert np.allclose(out[-1], orphan[0]), "orphan vertex moved"
    mv = out[nb:nb + 4] - V[nb:nb + 4]
    assert np.allclose(mv, mv[0], atol=1e-12), "button not carried rigidly"
    assert mv[0] @ d > 0.015, "button left behind"
    rings = np.linalg.norm(out[:nb], axis=1)
    # transition: no vertex moved by more than the dent depth + margin, and the
    # undented rim moves at most a few mm (smoothing), never inward
    disp = np.linalg.norm(out[:nb] - gv, axis=1)
    assert disp.max() <= 0.035 + 1e-9
    radial = ((out[:nb] - gv) * _normalize(gv)).sum(1)
    assert radial.min() > -1e-9, "a vertex was pulled inward"
    rim = (~dent) & (cosang > np.cos(np.radians(40)))
    print(f"[ok] push_out sphere: {nb} verts in {dt:.2f}s, min signed dist {sd.min()*1000:.2f} mm, "
          f"dent radius {rings[dent].min():.4f}..{rings[dent].max():.4f}, "
          f"rim smoothing {disp[rim].max()*1000:.2f} mm, button moved {mv[0] @ d*1000:.1f} mm")

    # 4b. cylinder: a sleeve modelled 5 mm too thin inside the arm
    av, af = _tube(0.040, -0.3, 0.3, nu=40, nz=40)
    sv, sf = _tube(0.035, -0.2, 0.2, nu=32, nz=24)
    out = push_out(sv, sf, [(av, af)], margin=0.004)
    sd, _, _ = Surface(av, af).signed(out)
    r = np.linalg.norm(out[:, :2], axis=1)
    assert sd.min() >= 0.004 - 2e-4, sd.min()
    assert np.ptp(r) < 0.003, "sleeve not round any more"
    print(f"[ok] push_out cylinder: min signed dist {sd.min()*1000:.2f} mm, radius {r.min():.4f}..{r.max():.4f}")

    # 4c. second layer: a jacket on a shirt that already sits on the arm
    jv, jf = _tube(0.041, -0.2, 0.2, nu=32, nz=24)
    shirt = (_tube(0.044, -0.25, 0.25, nu=36, nz=30))
    out = push_out(jv, jf, [(av, af), shirt], margin=0.004)
    sd2, _, _ = Surface(*shirt).signed(out)
    assert sd2.min() >= 0.004 - 2e-4, sd2.min()
    print(f"[ok] push_out over a lower layer: min dist to shirt {sd2.min()*1000:.2f} mm")

    # 5. tuck_top: torso tube + a sleeve hanging past the waist
    body_v, body_f = _tube(0.15, 0.5, 1.6, nu=48, nz=60)
    tv_, tf_ = _tube(0.17, 0.70, 1.40, nu=40, nz=36)
    sv_, sf_ = _tube(0.05, 0.75, 1.30, nu=16, nz=28, cx=0.30)
    V = np.vstack([tv_, sv_, [[9.0, 9.0, 9.0]]])
    F = np.vstack([tf_, sf_ + len(tv_)])
    waist = 1.0
    nv_, kept = tuck_top(V, F, waist, body_v, body_f)
    assert len(nv_) == len(V), "vertex count changed"
    torso_f = kept[(kept < len(tv_)).all(1)]
    sleeve_f = kept[(kept >= len(tv_)).all(1) & (kept < len(tv_) + len(sv_)).all(1)]
    assert len(sleeve_f) == len(sf_), "sleeve faces were trimmed"
    assert (nv_[torso_f][:, :, 2] >= waist - 0.04 - 1e-9).any(axis=1).all(), "a tail face survived"
    assert len(torso_f) < len(tf_)
    rr = np.linalg.norm(nv_[:len(tv_), :2], axis=1)
    z = V[:len(tv_), 2]
    used = np.zeros(len(V), bool)
    used[kept.ravel()] = True
    low = used[:len(tv_)] & (z < waist - 0.01)
    assert np.allclose(rr[low], 0.151, atol=2e-3), rr[low]
    assert np.allclose(rr[z > waist + 0.035], 0.17), "above the band moved"
    assert np.allclose(nv_[len(tv_):len(tv_) + len(sv_)], sv_), "sleeve moved"
    assert np.allclose(nv_[-1], [9, 9, 9])
    band = used[:len(tv_)] & (z >= waist - 0.01) & (z <= waist + 0.035)
    z_rings = np.unique(np.round(z[band], 5))
    r_rings = [rr[band & (np.abs(z - zr) < 1e-4)].mean() for zr in z_rings]
    assert np.all(np.diff(r_rings) >= -1e-6), f"band taper not monotone: {r_rings}"
    print(f"[ok] tuck_top: faces {len(F)} -> {len(kept)} (sleeve kept), tails dropped, "
          f"band r {rr[band].min():.4f}..{rr[band].max():.4f}")

    # 5b. tailor_fit: pulls a boxy sleeve gently closer to the arm
    boxy_v, boxy_f = _tube(0.060, -0.2, 0.2, nu=32, nz=24)
    slim = tailor_fit(boxy_v, boxy_f, Surface(av, af), target_gap=0.004, strength=0.5)
    r_slim = np.linalg.norm(slim[:, :2], axis=1)
    assert r_slim.max() < 0.055 and r_slim.min() > 0.044, (r_slim.min(), r_slim.max())
    print(f"[ok] tailor_fit: radius 0.060 -> {r_slim.min():.4f}..{r_slim.max():.4f}")

    # 6. taper_into_shoes
    leg_v, leg_f = _tube(0.05, 0.0, 0.9, nu=32, nz=60)
    tr_v, tr_f = _tube(0.09, 0.02, 0.9, nu=32, nz=45)
    shoe = np.array([[0.0, 0.0, 0.0], [0.0, 0.07, 0.12]])
    out = taper_into_shoes(tr_v, tr_f, shoe, leg_v, leg_f)
    r = np.linalg.norm(out[:, :2], axis=1)
    z = tr_v[:, 2]
    assert np.allclose(r[z <= 0.12], 0.0505, atol=1.5e-3), r[z <= 0.12]
    assert np.allclose(r[z >= 0.17], 0.09), "above the shaft moved"
    mid = (z > 0.12) & (z < 0.17)
    o = np.argsort(z[mid])
    assert np.all(np.diff(r[mid][o]) >= -1e-9)
    assert (r <= 0.09 + 1e-9).all()
    print(f"[ok] taper_into_shoes: cuff radius {r[z <= 0.12].max():.4f} under shoe top 0.12, "
          f"transition {r[mid].min():.4f}..{r[mid].max():.4f}")

    # 7. project_onto_surface keeps a thick part's thickness
    plane_v = np.array([[-1, -1, 0], [1, -1, 0], [1, 1, 0], [-1, 1, 0.]])
    plane_f = np.array([[0, 1, 2], [0, 2, 3]])
    xs = np.linspace(-0.03, 0.03, 7)
    X, Y = np.meshgrid(xs, xs)
    sheet = np.stack([X.ravel(), Y.ravel(), np.zeros(X.size)], 1)
    tie = np.vstack([sheet + [0, 0, -0.003], sheet + [0, 0, 0.003]])  # 6 mm thick, half inside
    far = np.array([[0, 0, 0.2]])
    out = project_onto_surface(np.vstack([tie, far]), (plane_v, plane_f), gap=0.004, max_dist=0.05)
    zb, zf = out[:len(sheet), 2], out[len(sheet):len(tie), 2]
    assert np.allclose(zb, 0.004) and np.allclose(zf, 0.010), (zb, zf)
    assert np.allclose(out[-1], far[0])
    print("[ok] project_onto_surface: back at gap, thickness kept, far vertex untouched")
    print("collision.py self-tests passed")


if __name__ == "__main__":
    _self_test()
