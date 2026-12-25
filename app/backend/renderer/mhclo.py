"""MakeHuman clothes (.mhclo + .obj, CC0 asset packs) on the Anny mannequin.

Like clothes in games: every garment is a modelled mesh bound to the body.
Each garment vertex = w0*B[a] + w1*B[b] + w2*B[c] + offset * body scale,
where B is the body in MakeHuman's hm08 topology - which Anny produces with
topology="anny-full" (19158 vertices, helpers included), posed.
`delete_verts` are body vertices hidden under the garment (no skin poking
through).

MakeHuman axes are Y up / Z forward; Anny's are Z up / -Y forward. The
scale factors are measured on the REST body, and offsets rotate with the
body's local surface frame (or the garment is skinned with Anny's bones via
`fit_skinned`) so sleeves/trousers/shoes never clip into bent limbs.
"""
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path
from typing import List, Optional

import numpy as np

BODY_VERTS = 13380  # hm08: body vertices first, helper geometry after


def to_mh(v):
    """Anny (x, y, z) -> MakeHuman axes (x, up, forward)."""
    return np.stack([v[..., 0], v[..., 2], -v[..., 1]], axis=-1)


def from_mh(v):
    return np.stack([v[..., 0], -v[..., 2], v[..., 1]], axis=-1)


def _tri_frames(pts: np.ndarray):
    """Orthonormal frame matrices (n, 3, 3) with columns [e1, e2, e3] for
    reference triangles `pts` (n, 3, 3), plus a boolean `valid` mask."""
    u = pts[:, 1] - pts[:, 0]
    v = pts[:, 2] - pts[:, 0]
    un = np.linalg.norm(u, axis=1, keepdims=True)
    e1 = u / np.maximum(un, 1e-12)
    n = np.cross(u, v)
    nn = np.linalg.norm(n, axis=1, keepdims=True)
    e3 = n / np.maximum(nn, 1e-12)
    e2 = np.cross(e3, e1)
    valid = (un[:, 0] > 1e-9) & (nn[:, 0] > 1e-12)
    frames = np.stack([e1, e2, e3], axis=-1)  # columns are basis vectors
    return frames, valid


@dataclass
class Clothes:
    name: str
    refs: np.ndarray        # (n, 3) body vertex indices
    weights: np.ndarray     # (n, 3)
    offsets: np.ndarray     # (n, 3) MakeHuman axes
    scales: dict            # axis -> (vert a, vert b, reference distance)
    delete_verts: np.ndarray
    faces: List[List[int]]  # obj faces (vertex indices), quads or tris
    face_uvs: List[List[int]]
    uvs: np.ndarray         # (m, 2)
    z_depth: int = 50
    texture: Optional[str] = None
    tags: List[str] = field(default_factory=list)
    # set by `recut`: the vertices moved in rest pose, and those added on a cut
    stretch: Optional[np.ndarray] = None    # (n, 3) metres, Anny axes
    cuts: tuple = ()        # per cut: ((m, 2) vertex pairs, (m,) position between them)
    # set by `attach` (trims.py), after the cuts, per piece: ((m, 3) garment vertices,
    # (m, 3) weights, (m, 3) offset from there at rest, (m, 3, 3) those triangles' rest frames)
    pieces: tuple = ()

    def _with_cuts(self, v: np.ndarray) -> np.ndarray:
        for pairs, t in self.cuts:
            v = np.vstack([v, v[pairs[:, 0]] * (1 - t[:, None]) + v[pairs[:, 1]] * t[:, None]])
        for corners, weights, offset, frames in self.pieces:
            now, ok = _tri_frames(v[corners])
            turned = np.einsum("nij,nkj,nk->ni", now, frames, offset)
            v = np.vstack([v, (v[corners] * weights[:, :, None]).sum(axis=1) + np.where(ok[:, None], turned, offset)])
        return v

    def _scale(self, mh_ref: np.ndarray) -> np.ndarray:
        scale = np.ones(3)
        for axis, (a, b, ref) in self.scales.items():
            scale[axis] = abs(mh_ref[a, axis] - mh_ref[b, axis]) / ref
        return scale

    def active_mask(self) -> np.ndarray:
        """Boolean mask of vertices actually used by `self.faces` (split_parts
        keeps all suit vertices in .mhclo/.obj while dropping other parts' faces)."""
        mask = np.zeros(len(self.refs) + sum(len(t) for _, t in self.cuts)
                        + sum(len(p[0]) for p in self.pieces), dtype=bool)
        for f in self.faces:
            for idx in f:
                if 0 <= idx < len(mask):
                    mask[idx] = True
        return mask

    def fit(self, body: np.ndarray, rest_body: Optional[np.ndarray] = None) -> np.ndarray:
        """Garment vertices on a body (Anny anny-full vertices, metres).
        When `rest_body` is provided, `scale` is measured on `rest_body` and
        each vertex's offset is rotated from its reference triangle's rest
        frame into the posed frame so offsets follow bent limbs."""
        return self._with_cuts(self._fit(body, rest_body))

    def _fit(self, body: np.ndarray, rest_body: Optional[np.ndarray] = None) -> np.ndarray:
        mh = to_mh(body)
        base = (mh[self.refs] * self.weights[:, :, None]).sum(axis=1)
        mh_ref = mh if rest_body is None else to_mh(rest_body)
        scaled = self.offsets * self._scale(mh_ref)
        if self.stretch is not None:
            scaled = scaled + to_mh(self.stretch)
        if rest_body is not None:
            f_rest, ok_r = _tri_frames(mh_ref[self.refs])
            f_pose, ok_p = _tri_frames(mh[self.refs])
            ok = ok_r & ok_p
            if ok.any():
                # R = F_pose @ F_rest.T rotates a vector from rest frame to posed frame
                rot = np.einsum("nij,nkj->nik", f_pose[ok], f_rest[ok])
                scaled = scaled.copy()
                scaled[ok] = np.einsum("nij,nj->ni", rot, scaled[ok])
        return from_mh(base + scaled)

    def fit_skinned(self, rest_body: np.ndarray, bone_poses_rest: np.ndarray,
                    bone_poses_posed: np.ndarray, vertex_bone_indices: np.ndarray,
                    vertex_bone_weights: np.ndarray,
                    posed_body: Optional[np.ndarray] = None) -> np.ndarray:
        """Fit on `rest_body` and deform via Linear Blend Skinning using Anny's
        bone transforms transferred from the 3 reference body vertices.
        Any vertex referencing an unskinned helper vertex falls back to
        frame-rotated `fit(posed_body, rest_body=rest_body)`."""
        v_rest = self._fit(rest_body)
        n_skin = len(vertex_bone_indices)
        # relative 4x4 bone transform from rest pose to posed pose
        rel = bone_poses_posed @ np.linalg.inv(bone_poses_rest)  # (B, 4, 4)
        valid_ref = (self.refs < n_skin).all(axis=1)
        out = v_rest.copy()
        if valid_ref.any():
            r_idx = self.refs[valid_ref]                      # (M, 3)
            r_w = self.weights[valid_ref]                     # (M, 3)
            # gather bone indices & weights for each of the 3 reference vertices: (M, 3, K)
            b_idx = vertex_bone_indices[r_idx]
            b_w = vertex_bone_weights[r_idx] * r_w[:, :, None]  # (M, 3, K)
            m = len(r_idx)
            b_idx_flat = b_idx.reshape(m, -1)                 # (M, 3K)
            b_w_flat = b_w.reshape(m, -1)                     # (M, 3K)
            w_sum = b_w_flat.sum(axis=1, keepdims=True)
            has_w = w_sum[:, 0] > 1e-8
            if has_w.any():
                b_w_norm = b_w_flat[has_w] / w_sum[has_w]
                # blend 4x4 matrices per vertex
                mats = (rel[b_idx_flat[has_w]] * b_w_norm[:, :, None, None]).sum(axis=1)  # (M', 4, 4)
                pts = v_rest[valid_ref][has_w]
                transformed = np.einsum("nij,nj->ni", mats[:, :3, :3], pts) + mats[:, :3, 3]
                sel = np.flatnonzero(valid_ref)[has_w]
                out[sel] = transformed
                valid_ref[np.flatnonzero(valid_ref)[~has_w]] = False
            else:
                valid_ref[:] = False
        if (~valid_ref).any() and posed_body is not None:
            fb = self._fit(posed_body, rest_body=rest_body)
            out[~valid_ref] = fb[~valid_ref]
        return self._with_cuts(out)

    def triangles(self):
        """(tris vertex indices, tris uv indices)."""
        tv, tu = [], []
        for f, u in zip(self.faces, self.face_uvs):
            for i in range(1, len(f) - 1):
                tv.append((f[0], f[i], f[i + 1]))
                tu.append((u[0], u[i], u[i + 1]))
        return np.array(tv, dtype=np.int64).reshape(-1, 3), np.array(tu, dtype=np.int64).reshape(-1, 3)


def _ranges(tokens):
    """'1355 - 1357 1361' -> [1355, 1356, 1357, 1361] (ranges are spaced)."""
    out, i = [], 0
    while i < len(tokens):
        if i + 2 < len(tokens) and tokens[i + 1] == "-":
            out.extend(range(int(tokens[i]), int(tokens[i + 2]) + 1))
            i += 3
        else:
            out.append(int(tokens[i]))
            i += 1
    return out


@lru_cache(maxsize=128)
def load(mhclo_path: str) -> Clothes:
    path = Path(mhclo_path)
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    meta, refs, weights, offsets, delete = {}, [], [], [], []
    section = None
    for line in lines:
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        head = s.split()[0]
        if head == "verts":
            section = "verts"
            continue
        if head == "delete_verts":
            section = "delete"
            continue
        if section == "verts" and head[0].isdigit():
            p = s.split()
            if len(p) >= 9:
                refs.append([int(x) for x in p[:3]])
                weights.append([float(x) for x in p[3:6]])
                offsets.append([float(x) for x in p[6:9]])
            else:  # a vertex pinned to a single body vertex
                refs.append([int(p[0])] * 3)
                weights.append([1.0, 0.0, 0.0])
                offsets.append([0.0, 0.0, 0.0])
            continue
        if section == "delete" and (head[0].isdigit()):
            delete.extend(_ranges(s.split()))
            continue
        if refs or section == "delete":  # some files name the material between "verts" and its rows
            section = None
        meta.setdefault(head, []).append(s.split()[1:])
    scales = {}
    for axis, key in enumerate(("x_scale", "y_scale", "z_scale")):
        if key in meta:
            a, b, ref = meta[key][0]
            scales[axis] = (int(a), int(b), float(ref))
        elif f"l_shear_{key[0]}" in meta or f"shear_{key[0]}" in meta:
            # newer MakeClothes: "a b x1 x2", scale = (B[a]-B[b]) / (x1-x2)
            a, b, x1, x2 = (meta.get(f"l_shear_{key[0]}") or meta[f"shear_{key[0]}"])[0]
            scales[axis] = (int(a), int(b), abs(float(x1) - float(x2)))
    obj = path.parent / meta["obj_file"][0][0]
    faces, face_uvs, uvs = [], [], []
    for line in obj.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("vt "):
            uvs.append([float(x) for x in line.split()[1:3]])
        elif line.startswith("f "):
            parts = [p.split("/") for p in line.split()[1:]]
            faces.append([int(p[0]) - 1 for p in parts])
            face_uvs.append([int(p[1]) - 1 if len(p) > 1 and p[1] else 0 for p in parts])
    texture = None
    mat = path.parent / meta["material"][0][0] if "material" in meta else None
    if mat and mat.exists():
        for line in mat.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("diffuseTexture"):
                texture = str(path.parent / line.split()[1])
    return Clothes(
        name=meta.get("name", [[path.stem]])[0][0],
        refs=np.array(refs), weights=np.array(weights), offsets=np.array(offsets),
        scales=scales, delete_verts=np.array(sorted(set(delete)), dtype=int),
        faces=faces, face_uvs=face_uvs, uvs=np.array(uvs) if uvs else np.zeros((1, 2)),
        z_depth=int(meta.get("z_depth", [[50]])[0][0]), texture=texture,
        tags=[t[0].lower() for t in meta.get("tag", []) if t],
    )


# ---------------------------------------------------------------- recut
# One model serves many types: a crop top is a tee cut at the waist, a gilet a
# jacket without sleeves, a maxi dress a longer shift dress. Works in rest pose
# (A-pose arms) and leaves clean edges: faces are split along the cut.

ARM_R = 0.085     # m round the arm's axis: the arm in its sleeve, left alone by hems and flares
SLEEVE_R = 0.12   # ... where a sleeve is cut; more would bite into the waist, beside a hanging arm
V_HALF = 0.07     # half the width of a V neck, at the neckline it is cut into
ARMHOLE = 0.012   # m from the shoulder joint out to a sleeveless garment's edge


@dataclass(frozen=True)
class Marks:
    """Where the recut measures from, on the rest body (Anny axes, metres)."""
    shoulders: tuple   # (left, right) joints
    wrists: tuple
    hip: float         # heights
    knee: float
    ankle: float
    legs: tuple = ()   # per leg: (hip joint, ankle joint)

    def level(self, t: float) -> float:
        """Height of a `layering.Sub.length`: 0 waist, 1 hip, 2 crotch, 3 knee, 4 ankle; < 0 above the waist."""
        span = self.shoulders[0][2] - self.hip
        z = [self.hip + 0.35 * span, self.hip, self.hip - 0.2 * span, self.knee, self.ankle]
        i = int(np.clip(np.floor(t), 0, 3))
        return float(z[i] + (z[i + 1] - z[i]) * (t - i))

    def on_arm(self, v: np.ndarray):
        """(metres past the shoulder along the arm, metres from the arm's axis), the nearest
        arm. Seen from the front: elbows bend forward, away from the straight axis."""
        s, d = [], []
        v = v * [1, 0, 1]
        for sh, wr in zip(self.shoulders * np.array([1, 0, 1]), self.wrists * np.array([1, 0, 1])):
            axis = (wr - sh) / np.linalg.norm(wr - sh)
            along = (v - sh) @ axis
            s.append(along)
            d.append(np.linalg.norm(v - sh - along[:, None] * axis, axis=1))
        i = np.argmin(d, axis=0)
        return np.choose(i, s), np.choose(i, d)


def attach(c: Clothes, rest_body: np.ndarray, corners: np.ndarray, weights: np.ndarray, points: np.ndarray) -> Clothes:
    """`c` with `points` (rest pose) added after its vertices, each carried by
    three of the garment's own. The caller adds the faces; don't recut after."""
    v = c.fit(rest_body)
    frames, _ = _tri_frames(v[corners])
    offset = points - (v[corners] * weights[:, :, None]).sum(axis=1)
    return replace(c, pieces=c.pieces + ((corners, weights, offset, frames),))


def outline(c: Clothes, rest_body: np.ndarray) -> np.ndarray:
    """Points all along the garment's edges at rest: a low-poly model has too
    few vertices to measure a slice of it."""
    v = c.fit(rest_body)
    e = np.array([(f[i], f[i - 1]) for f in c.faces for i in range(len(f))])
    e = np.unique(np.sort(e, axis=1), axis=0)
    t = np.linspace(0, 1, 7)[:, None, None]
    return (v[e[:, 0]] * (1 - t) + v[e[:, 1]] * t).reshape(-1, 3)


def _clip(c: Clothes, away: np.ndarray) -> Clothes:
    """Drop the part of the garment where the per-vertex `away` is > 0,
    splitting the faces that cross 0."""
    inside = away <= 0
    n = len(away)
    faces, face_uvs, uvs = [], [], [tuple(u) for u in c.uvs]
    new, pairs, ts = {}, [], []
    for f, u in zip(c.faces, c.face_uvs):
        k = inside[f]
        if k.all():
            faces.append(f)
            face_uvs.append(u)
            continue
        if not k.any():
            continue
        of, ou = [], []
        for i in range(len(f)):
            a, b, ua, ub = f[i], f[(i + 1) % len(f)], u[i], u[(i + 1) % len(f)]
            if inside[a]:
                of.append(a)
                ou.append(ua)
            if inside[a] != inside[b]:
                e = (min(a, b), max(a, b))
                if e not in new:
                    new[e] = n + len(pairs)
                    pairs.append(e)
                    ts.append(away[e[0]] / (away[e[0]] - away[e[1]]))
                t = away[a] / (away[a] - away[b])
                of.append(new[e])
                ou.append(len(uvs))
                uvs.append(tuple(c.uvs[ua] * (1 - t) + c.uvs[ub] * t))
        if len(of) >= 3:
            faces.append(of)
            face_uvs.append(ou)
    cut = ((np.array(pairs), np.array(ts)),) if pairs else ()
    return replace(c, faces=faces, face_uvs=face_uvs, uvs=np.array(uvs), cuts=c.cuts + cut)


def recut(c: Clothes, rest_body: np.ndarray, m: Marks, hem: Optional[float] = None,
          sleeve: Optional[float] = None, top: Optional[float] = None, lengthen: bool = True,
          flare: Optional[tuple] = None, two_legs: bool = False, squeeze: bool = False,
          widths: Optional[list] = None, v_neck: Optional[float] = None) -> Clothes:
    """`c` with its hem at height `hem` (cut, or stretched down when it ends
    higher and `lengthen`), sleeves ending at the fraction `sleeve` of the arm
    (0 = sleeveless) and nothing above height `top`. `flare` (amount, from
    height): widens it evenly from there to `amount` more at the hem, round the
    body or round each leg (`two_legs`); `widths` [(height, factor), ...] sets
    how much instead. `squeeze`: a hem a little too low is pulled up, so its
    ribbing or edge stays, instead of cut. `v_neck`: a V that deep cut into the
    front, from the neckline down. A cut that would leave nothing is
    skipped."""
    def moved(c, by):  # vertices on a cut follow the ones they lie between
        by = by[:len(c.refs)]
        return replace(c, stretch=by if c.stretch is None else c.stretch + by)

    on_arm = m.on_arm

    def clip(c, away):
        out = _clip(c, away)
        return out if out.faces else c

    if v_neck:
        v = c.fit(rest_body)
        mid = float(np.mean([s[1] for s in m.shoulders]))
        front = c.active_mask() & (v[:, 1] < mid) & (np.abs(v[:, 0]) < 0.03)
        if front.any():
            tip = v[front, 2].max() - v_neck
            line = tip + np.abs(v[:, 0]) * v_neck / V_HALF
            c = clip(c, np.minimum(v[:, 2] - line, mid - v[:, 1]))
    if top is not None:
        v = c.fit(rest_body)
        s, d = on_arm(v)
        # what hangs from the shoulders goes too, hands reach below the waist
        c = clip(c, np.maximum(v[:, 2] - top, np.where(s > 0, ARM_R - d, -1.0)))
    if hem is not None:
        v = c.fit(rest_body)
        s, d = on_arm(v)
        arm = np.where(s > 0, d - ARM_R, 1.0)  # A-pose hands hang as low as a jacket's hem
        body = c.active_mask() & (arm > 0)
        low = v[body, 2].min() if body.any() else hem
        high = m.level(-0.6)  # under the armpits
        if squeeze and low < hem and (high - hem) > 0.75 * (high - low):
            up = np.zeros_like(v)
            up[:, 2] = np.maximum(high - v[:, 2], 0.0) * (arm > 0) * (1 - (high - hem) / (high - low))
            c = moved(c, up)
        elif low < hem:
            c = clip(c, np.minimum(hem - v[:, 2], arm))
        elif lengthen and low - hem > 0.02:
            # from the waist down, or from the waistband if that sits lower
            pivot = min(m.level(0), float(v[body, 2].max()) - 0.02)
            below = np.maximum(pivot - v[:, 2], 0.0) * (arm > 0)
            drop = np.zeros_like(v)
            drop[:, 2] = -below * ((pivot - hem) / max(pivot - low, 1e-3) - 1.0)
            c = moved(c, drop)
    if flare is not None or widths:
        v = c.fit(rest_body)
        s, d = on_arm(v)
        body = c.active_mask() & ((s <= 0) | (d > ARM_R))
        amount, start = flare or (0.0, max(z for z, _ in widths))
        low = v[body, 2].min() if body.any() else start
        if start - low > 0.02:
            centre = np.zeros_like(v)
            if two_legs:
                for i, (hip, ankle) in enumerate(m.legs):
                    side = (v[:, 0] > 0) if hip[0] > 0 else (v[:, 0] <= 0)
                    t = np.clip((hip[2] - v[side, 2]) / (hip[2] - ankle[2]), 0, 1)[:, None]
                    centre[side] = hip + (ankle - hip) * t
            else:
                centre[:, 1] = np.median(v[body & (v[:, 2] < start), 1])
            if widths:
                z, k = np.array(sorted(widths)).T
                more = (np.interp(v[:, 2], z, k) - 1) * body
            else:
                more = amount * np.clip((start - v[:, 2]) / (start - low), 0, 1) * body
            c = moved(c, (v - centre) * more[:, None] * [1, 1, 0])
    if sleeve is not None and sleeve < 1:
        v = c.fit(rest_body)
        if sleeve > 0:
            s, d = on_arm(v)
            arm_len = np.linalg.norm(m.wrists[0] - m.shoulders[0])
            # wider toward the hand, where the torso is far and cuffs are loose
            away = np.minimum(s - sleeve * arm_len, SLEEVE_R + 0.5 * np.maximum(s - 0.2, 0) - d)
        else:  # armhole: upright through the shoulder, down to the armpit
            sh = m.shoulders[0]
            out = np.abs(v[:, 0]) - abs(sh[0]) - ARMHOLE
            _, d = on_arm(v)
            away = np.minimum(out, 0.17 - d)  # the armpit's folds too; the torso is inside `out`
        c = clip(c, away)
    return c


# ---------------------------------------------------------------- photo texture
# A front flat-lay photo looks like the garment seen from the front in the
# neutral pose: the same landmarks (collar, shoulders, hem, waistband) are
# found on the 3D garment's front projection, so fabric.photo_coords can
# place the photo on it.

def landmarks(px: np.ndarray, kind: str, k: dict, active: Optional[np.ndarray] = None) -> dict:
    """Garment landmarks on its front projection (body image px, y down),
    named like the worker's photo anchors; `_l` = the wearer's left = image right.
    `active`: optional boolean mask / index array of used vertices so orphan
    suit vertices (split_parts) don't skew the hem/collar."""
    pts = px[active] if active is not None else px
    if len(pts) == 0:
        return {}
    x, y = pts[:, 0], pts[:, 1]
    cx = k["neck"][0]
    out = {}

    def lowest(side):
        sel = (x > cx) if side == "l" else (x < cx)
        if not sel.any():
            sel = np.ones(len(x), dtype=bool)
        ys = y[sel]
        low = ys.max()
        return [float(x[sel][ys > low - 6].mean()), float(low)]

    out["hem_l"], out["hem_r"] = lowest("l"), lowest("r")
    if kind == "legs":
        top = y.min()
        band = y < top + 12
        out["top_l"] = [float(x[band].max()), float(top)]
        out["top_r"] = [float(x[band].min()), float(top)]
        out["collar"] = [float(cx), float(top)]
        # crotch: the highest garment point between the legs; leg centres
        # halfway down and at the hem
        mid = np.abs(x - cx) < 8
        low_mid = y[mid & (y > top + 0.2 * (out["hem_l"][1] - top))]
        if len(low_mid):
            crotch = float(low_mid.min())
            out["crotch"] = [float(cx), crotch]
            for t, name in ((0.5, "knee"), (0.95, "shin")):
                yy = crotch + t * (max(out["hem_l"][1], out["hem_r"][1]) - crotch)
                row = np.abs(y - yy) < 10
                for s, sel in (("l", x > cx), ("r", x < cx)):
                    if (row & sel).sum() > 2:
                        out[f"{name}_{s}"] = [float(x[row & sel].mean()), float(yy)]
        return out
    near = np.abs(x - cx) < 25
    out["collar"] = [float(cx), float(y[near].min() if near.any() else y.min())]
    chest_half = k["chest_l"][0] - cx
    mid_chest = k["shoulder_l"][1] + 0.35 * (k["waist"][1] - k["shoulder_l"][1])
    band = (np.abs(y - mid_chest) < 15) & (np.abs(x - cx) < 1.35 * chest_half)
    if band.sum() > 4:
        for s, edge in (("l", x[band].max()), ("r", x[band].min())):
            col = np.abs(x - edge) < 10
            if col.any():
                out[f"shoulder_{s}"] = [float(edge), float(y[col].min())]
            d = np.asarray(k[f"wrist_{s}"]) - np.asarray(k[f"shoulder_{s}"])
            dn = np.linalg.norm(d)
            if dn > 1e-6:
                d = d / dn
                side = (x > edge) if s == "l" else (x < edge)
                if side.sum() > 4:
                    along = (pts[side] - np.asarray(k[f"shoulder_{s}"])) @ d
                    out[f"sleeve_{s}"] = [float(v) for v in pts[side][np.argmax(along)]]
    return out


if __name__ == "__main__":
    # 1. fit(..., rest_body=...) rotates offsets on a 90-degree rotated limb (Anny Z-up)
    # Rest triangle in XY plane on top of an arm along +X; offset points +Z (outward)
    rest_b = np.array([[0.0, 0.0, 0.0], [0.1, 0.0, 0.0], [0.0, 0.1, 0.0], [1.0, 0.0, 0.0]])
    # Rotate arm 90 deg around Y: +X -> -Z, +Z -> +X
    R90 = np.array([[0.0, 0.0, 1.0], [0.0, 1.0, 0.0], [-1.0, 0.0, 0.0]])
    posed_b = rest_b @ R90.T
    # mhclo offset in MH axes (x, up=+Z_anny, fwd=-Y_anny): +0.02 in MH Y = +0.02 in Anny Z
    clo = Clothes(
        name="sleeve_test",
        refs=np.array([[0, 1, 2]]),
        weights=np.array([[1.0, 0.0, 0.0]]),
        offsets=np.array([[0.0, 0.02, 0.0]]),
        scales={0: (0, 3, 1.0)},  # x_scale would collapse to 0 if measured on posed_b!
        delete_verts=np.zeros(0, int),
        faces=[[0]], face_uvs=[[0]], uvs=np.zeros((1, 2)),
    )
    v_rest = clo.fit(rest_b)
    assert np.allclose(v_rest[0], [0.0, 0.0, 0.02], atol=1e-6), v_rest
    v_rot = clo.fit(posed_b, rest_body=rest_b)
    # rotated +Z offset should now point along +X: [0.02, 0, 0]
    assert np.allclose(v_rot[0], [0.02, 0.0, 0.0], atol=1e-6), v_rot

    # 2. fit_skinned transforms cleanly with 90-degree bone rotation
    T_rest = np.eye(4)[None]
    T_pose = np.eye(4)[None]
    T_pose[0, :3, :3] = R90
    v_skin = clo.fit_skinned(rest_b, T_rest, T_pose, np.zeros((4, 1), int), np.ones((4, 1)), posed_body=posed_b)
    assert np.allclose(v_skin[0], [0.02, 0.0, 0.0], atol=1e-6), v_skin

    # 3. landmarks(..., active=...) ignores orphan suit trouser vertices
    k_dummy = {"neck": [600, 300], "chest_l": [700, 500], "shoulder_l": [720, 400],
               "shoulder_r": [480, 400], "waist": [600, 700], "wrist_l": [850, 750], "wrist_r": [350, 750]}
    jacket_px = np.array([[550, 320], [650, 320], [540, 750], [660, 750]], float)
    trouser_orphans = np.array([[550, 1600], [650, 1600]], float)
    all_px = np.vstack([jacket_px, trouser_orphans])
    active = np.array([True, True, True, True, False, False])
    lm_all = landmarks(all_px, "top", k_dummy)
    lm_act = landmarks(all_px, "top", k_dummy, active=active)
    assert lm_all["hem_l"][1] == 1600.0
    assert lm_act["hem_l"][1] == 750.0

    # 4. recut: a tube (the torso) with a sleeve on each side, 5 cm rings
    def grid(p0, p1, r, steps):  # an open tube of quads from p0 to p1
        p0, p1 = np.array(p0, float), np.array(p1, float)
        ax = (p1 - p0) / np.linalg.norm(p1 - p0)
        e = np.cross(ax, [0.0, 1.0, 0.0])
        ang = np.linspace(0, 2 * np.pi, 12, endpoint=False)
        ring = r * (np.cos(ang)[:, None] * e + np.sin(ang)[:, None] * np.array([0.0, 1.0, 0.0]))
        pts = np.vstack([p0 + (p1 - p0) * t + ring for t in np.linspace(0, 1, steps + 1)])
        quads = [[j * 12 + i, j * 12 + (i + 1) % 12, (j + 1) * 12 + (i + 1) % 12, (j + 1) * 12 + i]
                 for j in range(steps) for i in range(12)]
        return pts, quads
    marks = Marks(((0.17, 0, 1.4), (-0.17, 0, 1.4)), ((0.55, 0, 1.02), (-0.55, 0, 1.02)), 0.95, 0.5, 0.08)
    marks = replace(marks, shoulders=tuple(map(np.array, marks.shoulders)), wrists=tuple(map(np.array, marks.wrists)))
    pts, quads = [], []  # the forearms come forward, as in the real rest pose
    for part in (((0, 0, 1.45), (0, 0, 0.9), 0.14, 11), ((0.15, 0, 1.4), (0.55, 0, 1.02), 0.06, 8),
                 ((-0.15, 0, 1.4), (-0.55, 0, 1.02), 0.06, 8)):
        v, q = grid(*part)
        quads += [[i + sum(map(len, pts)) for i in f] for f in q]
        pts.append(v)
    rest = np.vstack(pts)
    rest[:, 1] -= 0.8 * np.maximum(np.abs(rest[:, 0]) - 0.3, 0)
    n = len(rest)
    top_c = Clothes("top", np.repeat(np.arange(n)[:, None], 3, 1), np.tile([1.0, 0, 0], (n, 1)), np.zeros((n, 3)),
                    {}, np.zeros(0, int), quads, quads, rest[:, [0, 2]])

    def shape(**kw):
        g = recut(top_c, rest, marks, **kw)
        v = g.fit(rest)
        assert len(v) == len(g.active_mask()) and max(map(max, g.faces)) < len(v)
        assert max(map(max, g.face_uvs)) < len(g.uvs)
        moved = g.fit_skinned(rest, np.eye(4)[None], np.eye(4)[None], np.zeros((n, 1), int), np.ones((n, 1)), rest)
        assert np.allclose(moved, v)
        return v[g.active_mask()]
    same = shape()
    assert len(same) == n
    crop = shape(hem=1.1)
    torso = np.abs(crop[:, 0]) < 0.2
    assert abs(crop[torso, 2].min() - 1.1) < 1e-6 and abs(crop[:, 0].max() - same[:, 0].max()) < 1e-6  # sleeves whole
    longer = shape(hem=0.6)
    assert abs(longer[:, 2].min() - 0.6) < 1e-6 and abs(longer[:, 2].max() - same[:, 2].max()) < 1e-6
    assert abs(shape(hem=0.6, lengthen=False)[:, 2].min() - 0.9) < 1e-6
    assert 0.25 < shape(sleeve=0.3)[:, 0].max() < 0.36
    cap = shape(sleeve=0.15)
    assert cap[np.abs(cap[:, 2] - 1.2) < 1e-6, 0].max() > 0.139  # no bite out of the waist
    bare = shape(sleeve=0)
    assert bare[:, 0].max() <= 0.17 + ARMHOLE + 1e-6 and abs(bare[:, 2].min() - 0.9) < 1e-6
    skirt = shape(top=1.2, hem=0.7)
    assert abs(skirt[:, 2].min() - 0.7) < 1e-6 and np.abs(skirt[:, 0]).max() < 0.15  # no sleeves left
    wide = shape(flare=(0.5, 1.1))
    assert abs(wide[np.abs(wide[:, 2] - 0.9) < 1e-6, 0].max() - 0.14 * 1.5) < 1e-6  # 50% more at the hem
    assert abs(wide[:, 0].max() - same[:, 0].max()) < 1e-6                         # the sleeves stay
    waisted = shape(widths=[(1.2, 1.0), (1.0, 0.8), (0.9, 1.3)])
    at = lambda g, z: g[(np.abs(g[:, 2] - z) < 1e-6) & (np.abs(g[:, 0]) < 0.25), 0].max()
    assert abs(at(waisted, 1.0) - 0.14 * 0.8) < 1e-6 and abs(at(waisted, 0.9) - 0.14 * 1.3) < 1e-6
    pulled = shape(hem=0.95, squeeze=True)
    assert abs(pulled[np.abs(pulled[:, 0]) < 0.2, 2].min() - 0.95) < 1e-6 and len(pulled) == n  # nothing cut off
    both = recut(recut(top_c, rest, marks, hem=0.7), rest, marks, hem=0.6)  # a second recut adds to the first
    assert abs(both.fit(rest)[:, 2].min() - 0.6) < 1e-6
    vee = shape(v_neck=0.2)  # only the front: down to a point in the middle
    mid_x = np.abs(vee[:, 0]) < 0.02
    assert 1.2 < vee[mid_x & (vee[:, 1] < 0), 2].max() < 1.31 and abs(vee[mid_x & (vee[:, 1] > 0), 2].max() - 1.45) < 1e-6
    line = outline(top_c, rest)
    assert len(line) > 5 * n and abs(line[:, 2].min() - 0.9) < 1e-6
    assert marks.level(3) == 0.5 and marks.level(-0.5) > marks.level(0) > marks.level(1) == 0.95
    print("mhclo.py self-tests passed")
