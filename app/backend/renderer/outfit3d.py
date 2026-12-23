"""Dress the 3D mannequin like a game character (plan 19, v6).

Every item type wears a modelled 3D garment (MakeHuman CC0 / CC-BY clothes
in app/infra/clothes, bound to the body through .mhclo in rest pose and
deformed with Anny's bone skinning / rotated frames so offsets follow bent
limbs). The item's photo is taken apart (fabric.py) into an illumination-
flattened base colour, period-aligned seamless tile (mapped at real-world
scale on native 360-degree UVs) and/or unmixed print decals (faded smoothly
to the front). Local BVH/SDF push-out (no cloth simulation) + 360-degree
occlusion and dynamic body-skin hiding eliminate clipping in both the still
render and the baked GLB 3D viewer.
"""
import os
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import List, Optional

import numpy as np

from app.backend.renderer import collision, dress, fabric, glb, mhclo, shading

CLOTHES = Path(os.getenv("CLOTHES", "/clothes"))

# item type -> (model for men, model for women)
MODEL = {
    **dict.fromkeys(["t_shirt", "undershirt", "tank_top", "top", "blouse"],
                    ("elvs_crude_t-shirt_male", "joepal_crude_t-shirt_female")),
    "polo": ("namuhekam_male_polo_shirt", "joepal_crude_t-shirt_female"),
    "shirt": ("elvs_male_shirt_untucked_bd1",) * 2,
    # jackets are cut out of suits (app/infra/clothes/split_parts.py)
    "blazer": ("toigo_male_blazer", "toigo_female_blazer"),
    **dict.fromkeys(["jacket", "denim_jacket", "leather_jacket", "bomber", "gilet", "puffer"],
                    ("toigo_male_jacket", "toigo_female_jacket")),
    **dict.fromkeys(["sweatshirt", "hoodie"], ("elvs_hooded_sweat_jacket1",) * 2),
    "sweater": ("mindfront_knitted_sweater_02",) * 2,
    **dict.fromkeys(["cardigan", "coat", "parka", "trench"], ("mindfront_cardigan_long_open_front",) * 2),
    **dict.fromkeys(["jeans", "trousers", "chinos", "sweatpants", "leggings", "tights"], ("toigo_wool_pants",) * 2),
    "shorts": ("cortu_jeans_shorts",) * 2,
    "skirt": ("toigo_tiered_mini_skirt",) * 2,
    **dict.fromkeys(["dress", "jumpsuit"], ("toigo_shift_dress",) * 2),
    "socks": ("joepal_crude_low_socks",) * 2,
    "sneakers": ("punkduck_running_shoes_01",) * 2,
    "boots": ("toigo_ankle_boots_male", "toigo_ankle_boots_female"),
    "dress_shoes": ("mindfront_shoes_oxford_male", "mindfront_shoes_oxford_female"),
    "loafers": ("mindfront_shoes_monk_strap_male", "mindfront_shoes_monk_strap_female"),
    "sandals": ("elvs_caesar_sandals1",) * 2,
    "heels": ("toigo_stiletto_booties",) * 2,
    "cap": ("mindfront_patrol_cap",) * 2,
    "hat": ("elvs_male_trilby_hat",) * 2,
    "beanie": ("mindfront_knitted_hat_01",) * 2,
    "glasses": ("spamrakuen_tbm_glasses_frames_01",) * 2,
    "sunglasses": ("elvs_ladies_sunglass1",) * 2,
    "tie": ("toigo_tie",) * 2,
    "bow_tie": ("toigo_bow_tie",) * 2,
    "gloves": ("toigo_gloves_short",) * 2,
    **dict.fromkeys(["bag", "backpack"], ("punkduck_handbag01",) * 2),
}
# no model: a solid 3D band round the body (Band): (height, gap, thickness) in metres
BANDS = {
    "belt": (0.034, 0.0022, 0.0038),
    "watch": (0.022, 0.0025, 0.0035),
    "bracelet": (0.009, 0.0020, 0.0025),
}
RIGID = {"head", "eyes", "neck", "waist", "wrist", "hands", "bag", "feet"}  # no cloth sim
COLLIDE = {"neck", "waist"}  # rigid, but tops settle over them (tie, belt)
# rigid slots that can still carry a pattern tile on their native UVs
PATTERN_RIGID = {"head", "neck", "bag"}
# garments that dynamically hide skin underneath (exclude thin/floating accessories)
HIDE_SKIN_SLOTS = {"torso", "legs", "full", "feet", "hands"}

# Subtle form-fit de-bulking parameters per subcategory: (target_gap_m, male_strength, female_strength).
# Counteracts MakeHuman's boxy male garment ease so mannequins keep their true proportions.
TAILOR_FIT = {
    **dict.fromkeys(["leggings", "tights", "tank_top", "undershirt"], (0.0025, 0.70, 0.75)),
    **dict.fromkeys(["jeans", "chinos"], (0.0045, 0.42, 0.62)),
    "trousers": (0.006, 0.30, 0.48),
    "sweatpants": (0.007, 0.25, 0.38),
    **dict.fromkeys(["t_shirt", "polo", "blouse", "shirt"], (0.0045, 0.36, 0.48)),
    **dict.fromkeys(["sweater", "sweatshirt", "hoodie"], (0.007, 0.26, 0.34)),
    **dict.fromkeys(["blazer", "jacket", "denim_jacket", "leather_jacket", "bomber", "gilet"], (0.0085, 0.22, 0.30)),
}


def _tailor_params(g: dress.Garment, female: bool):
    """Return (target_gap, strength) for `collision.tailor_fit`, or None."""
    spec = TAILOR_FIT.get(g.subcategory or "")
    if not spec:
        return None
    gap, s_m, s_f = spec
    strength = s_f if female else s_m
    tags_l = {str(t).lower() for t in (g.tags or ())}
    if tags_l & {"slim", "fitted", "skinny", "tight", "bodycon"}:
        strength = min(0.80, strength + 0.15)
    elif tags_l & {"oversized", "baggy", "loose", "relaxed"}:
        strength *= 0.40
    return gap, strength


@lru_cache(maxsize=1)
def _model():
    import anny
    import torch
    torch.set_num_threads(int(os.getenv("RENDER_THREADS", "8")))
    # same shape space as bodies.model(): user bodies carry local modifiers and
    # phenotypes past 0..1 (plan 16)
    return anny.Anny(topology="anny-full", local_changes="default",
                     extrapolate_phenotypes=True).to(dtype=torch.float32)


@lru_cache(maxsize=1)
def _skinning():
    """Anny's vertex skinning weights (indices, weights) on anny-full."""
    m = _model()
    return m.vertex_bone_indices.numpy(), m.vertex_bone_weights.numpy()


@lru_cache(maxsize=8)
def _rest(body: dress.BodySpec):
    """(rest_vertices, rest_bone_poses) for an unposed body shape in the same
    coordinate frame as `bone_poses` (so `bone_poses_posed @ inv(rest_bones)`
    maps rest vertices straight onto posed vertices with zero root offset)."""
    import torch
    m = _model()
    local = set(m.local_change_labels)
    with torch.no_grad():
        out = m(phenotype_kwargs={k: v for k, v in body.pheno.items() if k not in local},
                local_changes_kwargs={k: v for k, v in body.pheno.items() if k in local})
    return out["vertices"][0].numpy(), out["bone_poses"][0].numpy()


@lru_cache(maxsize=16)
def _posed(body: dress.BodySpec, pose_id: str):
    """(vertices, {bone: head position}, bone_poses 4x4) of the posed body."""
    import torch
    m = _model()
    pose = torch.from_numpy(np.asarray(body.params[pose_id], dtype=np.float32))
    local = set(m.local_change_labels)
    with torch.no_grad():
        out = m(pose_parameters=pose[None],
                phenotype_kwargs={k: v for k, v in body.pheno.items() if k not in local},
                local_changes_kwargs={k: v for k, v in body.pheno.items() if k in local})
    bp = out["bone_poses"][0].numpy()
    joints = dict(zip(m.bone_labels, bp[:, :3, 3]))
    return out["vertices"][0].numpy(), joints, bp


def full_body(body: dress.BodySpec, pose_id: str) -> np.ndarray:
    """The body in MakeHuman's hm08 topology (helpers included), posed."""
    return _posed(body, pose_id)[0]


def _fit_garment(c, body_verts, rest_verts, rest_bones, posed_bones, vbi, vbw):
    """Fit a Clothes (LBS skinned from rest pose) or Band on a posed body."""
    if isinstance(c, mhclo.Clothes):
        return c.fit_skinned(rest_verts, rest_bones, posed_bones, vbi, vbw, posed_body=body_verts)
    return c.fit(body_verts)


def _box_mesh(p0, right, fwd, up, x0, x1, y0, y1, z0, z1):
    """One crisp flat-shaded 3D box in a local (right, fwd, up) frame -> (verts, tris, uvs)."""
    corners = [
        p0 + x * right + y * fwd + z * up
        for z in (z0, z1) for y in (y0, y1) for x in (x0, x1)
    ]
    det = float(np.dot(np.cross(right, fwd), up))
    # Outward-facing quads for right-handed (right, fwd, up) (det > 0)
    quads = [
        (0, 2, 3, 1),  # -up (z0)
        (4, 5, 7, 6),  # +up (z1)
        (0, 1, 5, 4),  # -fwd (y0)
        (2, 6, 7, 3),  # +fwd (y1)
        (0, 4, 6, 2),  # -right (x0)
        (1, 3, 7, 5),  # +right (x1)
    ]
    verts, tris, uvs = [], [], []
    q_uv = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]
    for q in quads:
        if det < 0:
            q = (q[0], q[3], q[2], q[1])
        base = len(verts)
        for ci, uv in zip(q, q_uv):
            verts.append(corners[ci])
            uvs.append(uv)
        tris.append((base, base + 1, base + 2))
        tris.append((base, base + 2, base + 3))
    return np.asarray(verts, float), np.asarray(tris, np.int64), np.asarray(uvs, float)


class Band:
    """A solid 3D belt / watch / bracelet: a closed ring with real thickness
    and crisp top/bottom rims round a slice of vertices (of the body, or of
    the trousers/dress for a belt) picked on the neutral pose. Duck-types
    mhclo.Clothes for render_outfit."""

    def __init__(self, name, source, neutral, idx, height, gap, thickness=0.004, n=48):
        self.name, self.source, self.idx = name, source, idx
        self.height, self.gap, self.thickness, self.n = height, gap, thickness, n
        self.delete_verts, self.texture = np.zeros(0, int), None
        p = source(neutral)[idx]
        axis, ref = self._frame(p)
        r = p - p.mean(axis=0)
        ang = np.arctan2(r @ np.cross(axis, ref), r @ ref)
        self.bins = ((ang + np.pi) / (2 * np.pi) * n).astype(int) % n
        strip_uv = np.array([[j / n, v] for v in (0, 1) for j in range(n + 1)], dtype=float)
        self.uvs = np.vstack([strip_uv, strip_uv, strip_uv, strip_uv])
        self._last_outer = None
        self._last_axis = None

    @staticmethod
    def _frame(p):
        """The ring's axis (the slice's thinnest direction) and a direction across it."""
        _, vec = np.linalg.eigh(np.cov((p - p.mean(axis=0)).T))
        return vec[:, 0] * (1 if vec[2, 0] >= 0 else -1), vec[:, 2]

    def _base_ring(self, body):
        p = self.source(body)[self.idx]
        c = p.mean(axis=0)
        axis, _ = self._frame(p)
        ring = np.full((self.n, 3), np.nan)
        for j in range(self.n):
            if (self.bins == j).any():
                ring[j] = p[self.bins == j].mean(axis=0)
        ok = ~np.isnan(ring[:, 0])
        for d in range(3):
            ring[:, d] = np.interp(np.arange(self.n), np.flatnonzero(ok), ring[ok, d], period=self.n)
        return ring, c, axis

    def fit(self, body, target_obj=None):
        ring, c, axis = self._base_ring(body)
        r = ring - c
        r -= np.outer(r @ axis, axis)
        r_dir = r / np.maximum(np.linalg.norm(r, axis=1, keepdims=True), 1e-6)
        inner = c + r + self.gap * r_dir

        if target_obj is not None:
            surf = collision._as_surface(target_obj)
            if len(surf.f) > 0:
                # Snap inner face cleanly onto settled trousers/dress, then smooth
                # around the closed waist loop so the strap sits taut over folds.
                cl, _, nout, _ = surf.closest(c + r)
                nh = nout - np.outer(nout @ axis, axis)
                nh_norm = np.linalg.norm(nh, axis=1, keepdims=True)
                nh_unit = nh / np.maximum(nh_norm, 1e-6)
                use_nh = (nh_norm > 0.25) & ((nh_unit * r_dir).sum(axis=1, keepdims=True) > 0.25)
                r_dir = np.where(use_nh, nh_unit, r_dir)
                inner = cl + self.gap * r_dir
                for _ in range(3):
                    inner = 0.25 * np.roll(inner, 1, axis=0) + 0.5 * inner + 0.25 * np.roll(inner, -1, axis=0)
                    sd, cl2, n2 = surf.signed(inner)
                    lack = np.maximum(self.gap - sd, 0.0)
                    inner = inner + lack[:, None] * n2
                # Re-project slightly onto ring plane so strap height stays level
                inner_c = inner.mean(axis=0)
                inner = inner - np.outer((inner - inner_c) @ axis, axis) * 0.5

        outer = inner + self.thickness * r_dir
        self._last_outer = outer.copy()
        self._last_axis = axis.copy()

        # Close seam (m = n + 1) and emit 4 vertex-split strips for crisp rims
        in_c = np.vstack([inner, inner[:1]])
        out_c = np.vstack([outer, outer[:1]])
        half = axis * (self.height / 2.0)
        ib, it = in_c - half, in_c + half
        ob, ot = out_c - half, out_c + half
        # Strip 0: outer wall (+radial), Strip 1: inner wall (-radial),
        # Strip 2: top rim (+axis), Strip 3: bottom rim (-axis)
        return np.vstack([ob, ot, it, ib, ot, it, ib, ob])

    def triangles(self):
        m = self.n + 1
        tris = []
        for s in range(4):
            o = s * 2 * m
            for j in range(self.n):
                tris.append((o + j, o + j + 1, o + m + j + 1))
                tris.append((o + j, o + m + j + 1, o + m + j))
        tv = np.array(tris, dtype=np.int64)
        return tv, tv

    def buckle_geometry(self):
        """Procedural 3D metallic buckle frame + prong on the front (-Y) of the
        fitted belt. Returns (verts, tris, uvs) or None."""
        if self._last_outer is None or self._last_axis is None:
            return None
        outer = self._last_outer
        axis = self._last_axis / max(float(np.linalg.norm(self._last_axis)), 1e-9)
        cx = float(outer[:, 0].mean())
        front_cands = np.flatnonzero(np.abs(outer[:, 0] - cx) < 0.08)
        if len(front_cands) == 0:
            front_cands = np.arange(len(outer))
        fi = int(front_cands[np.argmin(outer[front_cands, 1])])
        p0 = outer[fi]
        t = outer[(fi + 1) % self.n] - outer[(fi - 1) % self.n]
        t -= np.dot(t, axis) * axis
        t_n = float(np.linalg.norm(t))
        right = t / t_n if t_n > 1e-6 else np.array([1.0, 0.0, 0.0])
        fwd = np.cross(right, axis)
        fwd_n = float(np.linalg.norm(fwd))
        fwd = fwd / fwd_n if fwd_n > 1e-6 else np.array([0.0, -1.0, 0.0])
        if fwd[1] > 0:  # Anny faces -Y
            fwd = -fwd
            right = -right
        W = 0.050
        H = self.height + 0.010
        b = 0.0055
        d_in, d_out = -0.0025, 0.0045
        parts = [
            _box_mesh(p0, right, fwd, axis, -W / 2, W / 2, d_in, d_out, H / 2 - b, H / 2),          # top bar
            _box_mesh(p0, right, fwd, axis, -W / 2, W / 2, d_in, d_out, -H / 2, -H / 2 + b),        # bottom bar
            _box_mesh(p0, right, fwd, axis, -W / 2, -W / 2 + b, d_in, d_out, -H / 2 + b, H / 2 - b),  # left bar
            _box_mesh(p0, right, fwd, axis, W / 2 - b, W / 2, d_in, d_out, -H / 2 + b, H / 2 - b),    # right bar
            _box_mesh(p0, right, fwd, axis, -W / 2 + b, 0.007, d_out - 0.0028, d_out + 0.0014, -0.0022, 0.0022),  # prong
        ]
        vs, ts, us = [], [], []
        off = 0
        for bv, bt, bu in parts:
            vs.append(bv)
            ts.append(bt + off)
            us.append(bu)
            off += len(bv)
        return np.vstack(vs), np.vstack(ts), np.vstack(us)


def band(sub: str, wearing, body: dress.BodySpec, rest_verts, rest_bones, neutral_bones, vbi, vbw):
    """The Band for a belt (over trousers or dress: None without) / watch / bracelet (left wrist)."""
    height, gap, thickness = BANDS[sub]
    neutral, joints, _ = _posed(body, "neutral")
    if sub == "belt":
        targets = [(g, c) for g, c in wearing if g.slot in ("legs", "full") and isinstance(c, mhclo.Clothes)]
        if not targets:
            return None
        tg, tc = targets[-1]
        v = tc.fit_skinned(rest_verts, rest_bones, neutral_bones, vbi, vbw, posed_body=neutral)
        act = tc.active_mask()
        if not act.any():
            return None
        if tg.slot == "legs":
            mid = float(v[act, 2].max()) - 0.027  # centered squarely on the waistband
        else:  # dress / jumpsuit: natural waist height above pelvis
            mid = float(joints["pelvis"][2]) + 0.08
        idx = np.flatnonzero(act & (np.abs(v[:, 2] - mid) < 0.015))
        if len(idx) < 4:
            return None
        return Band(sub, lambda b: tc.fit(b, rest_body=rest_verts), neutral, idx, height, gap, thickness)
    wrist, fore = joints["wrist.L"], joints["lowerarm02.L"]
    axis = (wrist - fore) / np.linalg.norm(wrist - fore)
    d = neutral[:mhclo.BODY_VERTS] - (wrist - 0.03 * axis)  # just above the wrist joint
    idx = np.flatnonzero((np.abs(d @ axis) < 0.006) & (np.linalg.norm(d, axis=1) < 0.06))
    return Band(sub, lambda b: b[:mhclo.BODY_VERTS], neutral, idx, height, gap, thickness)


def body_faces() -> np.ndarray:
    faces = _model().faces.numpy()
    if faces.shape[1] == 4:
        faces = np.concatenate([faces[:, [0, 1, 2]], faces[:, [0, 2, 3]]])
    return faces[(faces < mhclo.BODY_VERTS).all(axis=1)]


def _front_mask(vn: np.ndarray, tv: np.ndarray) -> np.ndarray:
    """Per-vertex smooth front-facing weight (1 on front -Y, 0 on back +Y) on
    the neutral pose so decals never show jagged triangle cutoffs or disappear
    when limbs rotate in a pose."""
    vnorm = collision.vertex_normals(vn, tv)
    t = np.clip((-vnorm[:, 1] - 0.05) / 0.35, 0.0, 1.0)
    w = t * t * (3.0 - 2.0 * t)
    # gently fade top-of-shoulder faces facing straight up
    top = np.clip((0.75 - vnorm[:, 2]) / 0.25, 0.0, 1.0)
    return (w * top).astype(np.float32)


def _tile_world_size(fab_tile: np.ndarray, q: Optional[np.ndarray], px: np.ndarray,
                     cam_n) -> tuple:
    """Real-world (width_m, height_m) of one repeat of `fab_tile`."""
    th, tw = fab_tile.shape[:2]
    if q is not None and len(q) >= 4:
        # body px per metre = SIZE[1] / WORLD_H; photo px per body px = median ratio
        _, _, world_w, world_h = cam_n
        px_per_m = dress.SIZE[1] / world_h
        dy_g = np.ptp(px[:, 1])
        dy_p = np.ptp(q[:, 1])
        if dy_g > 10.0 and dy_p > 10.0:
            photo_px_per_m = (dy_p / dy_g) * px_per_m
            if photo_px_per_m > 10.0:
                return float(tw / photo_px_per_m), float(th / photo_px_per_m)
    # fallback for rigid patterned accessories (tie, cap, bag): ~7 cm repeat
    aspect = tw / max(float(th), 1.0)
    return 0.07 * aspect, 0.07


def render_outfit(body: dress.BodySpec, pose_id: str, garments: List[dress.Garment], out_path: str,
                  model_path: Optional[str] = None) -> None:
    """`garments` bottom layer first (plan 11 draw order). `model_path`:
    also export the dressed scene as a GLB (glb.py) for the 3D viewer."""
    # tiles / decals live here until the GLB bake has read them
    with tempfile.TemporaryDirectory(prefix="outfit3d-") as tmp:
        _render_outfit(body, pose_id, garments, out_path, model_path, tmp)


def _render_outfit(body: dress.BodySpec, pose_id: str, garments: List[dress.Garment], out_path: str,
                   model_path: Optional[str], tmp: str) -> None:
    from PIL import Image

    rest_verts, rest_bones = _rest(body)
    neutral, _, neutral_bones = _posed(body, "neutral")
    posed, _, posed_bones = _posed(body, pose_id)
    vbi, vbw = _skinning()
    faces = body_faces()
    k = dress.keypoints_px(body)
    cam_n = dress.camera(neutral[:mhclo.BODY_VERTS])
    female = body.gender == "female"
    import bpy  # after torch (Anny): bpy needs the OpenMP runtime torch loads

    wearing = []
    for g in garments:
        name = MODEL.get(g.subcategory or "")
        if name:
            folder = CLOTHES / name[1 if female else 0]
            wearing.append((g, mhclo.load(str(next(folder.glob("*.mhclo"))))))
        elif g.subcategory in BANDS:
            b = band(g.subcategory, wearing, body, rest_verts, rest_bones, neutral_bones, vbi, vbw)
            if b is not None:
                wearing.append((g, b))

    # Defer bags until after torso garments so the strap projects cleanly onto the outer layer
    non_bags = [(g, c) for g, c in wearing if g.slot != "bag"]
    bags = [(g, c) for g, c in wearing if g.slot == "bag"]
    wearing = non_bags + bags

    # Pre-compute reference waist Z (from legs) and shoe top vertices (from feet)
    # for tucked tops and trousers worn into boots.
    waist_z: Optional[float] = None
    shoe_verts_list = []
    for g, c in wearing:
        if g.slot == "legs" and isinstance(c, mhclo.Clothes):
            vl = _fit_garment(c, posed, rest_verts, rest_bones, posed_bones, vbi, vbw)
            act = c.active_mask()
            if act.any():
                z_top = float(vl[act, 2].max())
                waist_z = z_top if waist_z is None else max(waist_z, z_top)
        elif g.slot == "feet" and g.role == "mid" and isinstance(c, mhclo.Clothes):
            vs = _fit_garment(c, posed, rest_verts, rest_bones, posed_bones, vbi, vbw)
            act = c.active_mask()
            if act.any():
                shoe_verts_list.append(vs[act])
    shoe_verts = np.vstack(shoe_verts_list) if shoe_verts_list else None

    scene, cam, _ = dress._scene()
    cx, cz, _, _ = dress.camera(posed[:mhclo.BODY_VERTS])
    cam.location = (cx, -5, cz)
    # Full body mesh: rely exclusively on border-safe dynamic hide_body_under
    # (static MakeHuman delete_verts leave holes at necklines, cuffs, and tucked waists)
    body_obj = dress._mesh(scene, "body", posed, faces)
    body_obj.data.materials.append(dress._material("skin", color=(0.73, 0.73, 0.75)))
    body_surface = collision.Surface(posed[:mhclo.BODY_VERTS], faces)
    collider_surfaces = [body_surface]

    drawn = []         # final Blender objects, bottom layer first
    drawn_slots = []   # matching slot name per object
    drawn_no_occlude = set()  # small hardware (e.g. belt buckle) that shouldn't punch holes behind it

    for i, (g, c) in enumerate(wearing):
        rigid = g.slot in RIGID
        kind = "legs" if g.slot == "legs" else "top"
        vn = _fit_garment(c, neutral, rest_verts, rest_bones, neutral_bones, vbi, vbw)
        if isinstance(c, Band) and g.slot == "waist":
            waist_objs = [o for s, o in zip(drawn_slots, drawn) if s in ("legs", "full")]
            vp = c.fit(posed, target_obj=waist_objs[-1] if waist_objs else None)
        else:
            vp = _fit_garment(c, posed, rest_verts, rest_bones, posed_bones, vbi, vbw)
        tv, tu = c.triangles()
        orig_active = c.active_mask() if isinstance(c, mhclo.Clothes) else np.ones(len(vn), dtype=bool)
        active = orig_active

        # Geometric tucking & boot-cuff tapering BEFORE tailor_fit / push_out
        if g.tucked and g.slot == "torso" and waist_z is not None and len(tv):
            vp, tv, keep_mask = collision.tuck_top(vp, tv, waist_z, posed[:mhclo.BODY_VERTS], faces, return_mask=True)
            tu = tu[keep_mask]
            act_new = np.zeros(len(vn), dtype=bool)
            if len(tv):
                act_new[tv.ravel()] = True
            active = act_new
        if g.into_shoes and g.slot == "legs" and shoe_verts is not None and len(tv):
            vp, tv, keep_mask = collision.taper_into_shoes(
                vp, tv, shoe_verts, posed[:mhclo.BODY_VERTS], faces, return_mask=True,
            )
            tu = tu[keep_mask]
            act_new = np.zeros(len(vn), dtype=bool)
            if len(tv):
                act_new[tv.ravel()] = True
            active = act_new

        # Surface projection for rigid accessories onto settled clothing underneath
        if g.slot == "neck" and g.subcategory in ("tie", "bow_tie"):
            torso_objs = [o for s, o in zip(drawn_slots, drawn) if s in ("torso", "full")]
            if torso_objs:
                vp = collision.project_tie_onto_front(vp, torso_objs[-1], gap=0.003, faces=tv)
        elif g.slot == "bag":
            torso_objs = [o for s, o in zip(drawn_slots, drawn) if s in ("torso", "full")]
            if torso_objs:
                vp = collision.project_onto_surface(vp, torso_objs[-1], gap=0.004, max_dist=0.04, faces=tv)

        # Smooth out LBS skinning sawtooth folds at compressed joints (armpits/elbows/knees)
        # before tailoring / push-out, leaving lapels, collars, pockets and hems untouched
        if not rigid and isinstance(c, mhclo.Clothes) and len(tv):
            vp = collision.smooth_joint_pinches(vp, c.fit(rest_verts), tv, iters=10, threshold=0.95)
            # Subtle silhouette tailoring to counteract MakeHuman's boxy garment ease
            tp = _tailor_params(g, female)
            if tp is not None:
                vp = collision.tailor_fit(vp, tv, body_surface, target_gap=tp[0], strength=tp[1])

        mesh = bpy.data.meshes.new(c.name)
        mesh.from_pydata(vp.tolist(), [], tv.tolist())
        mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
        mesh.uv_layers.new(name="uv").data.foreach_set("uv", c.uvs[tu.ravel()].astype(np.float32).ravel())

        detail = c.texture if c.texture and os.path.exists(c.texture) else None
        ao_path, bump_path, norm_path = shading.detail_maps(detail)

        fab = fabric.analyse(g.image, tags=g.tags) if g.image is not None else fabric.Fabric(g.color)
        px = dress.to_px(vn, cam_n)
        lm = mhclo.landmarks(px, kind, k, active=orig_active)
        q = fabric.photo_coords(
            px, lm, g.fit, g.image.shape[:2], kind=kind,
            photo_alpha=g.image[..., 3],
        ) if not rigid and g.image is not None and g.fit else None

        if q is None:  # accessories, shoes, or items without anchors
            keep_tile = fab.tile if g.slot in PATTERN_RIGID else None
            fab = fabric.Fabric(fab.colour, tile=keep_tile)

        def uv_layer(name, uv):
            mesh.uv_layers.new(name=name).data.foreach_set("uv", uv[tv.ravel()].astype(np.float32).ravel())

        tile_path = decals_path = None
        tile_uv_map = "uv"
        tile_uv_scale = (1.0, 1.0)
        if fab.tile is not None:
            px_act = px[orig_active] if orig_active.any() else px
            q_act = q[orig_active] if (q is not None and orig_active.any()) else q
            tile_world_m = _tile_world_size(fab.tile, q_act, px_act, cam_n)
            native_scale = shading.compute_tile_uv_scale(vn, tv, c.uvs, tu, tile_world_m) if len(tv) else None
            if native_scale is not None:
                tile_uv_map = "uv"
                tile_uv_scale = native_scale
            else:
                # fallback to planar tile UV if native UVs are degenerate
                th, tw = fab.tile.shape[:2]
                qq = q if q is not None else px
                uv_layer("tile", np.stack([qq[:, 0] / tw, -qq[:, 1] / th], axis=1))
                tile_uv_map = "tile"
                tile_uv_scale = (1.0, 1.0)
            tile_path = os.path.join(tmp, f"tile{i}.png")
            Image.fromarray(fab.tile).save(tile_path)

        use_front_attr = False
        if fab.decals is not None and q is not None:
            ph, pw = fab.decals.shape[:2]
            uv_layer("decal", np.stack([q[:, 0] / pw, 1.0 - q[:, 1] / ph], axis=1))
            decals_path = os.path.join(tmp, f"decals{i}.png")
            Image.fromarray(fab.decals).save(decals_path)
            # per-vertex smooth front-facing mask (no jagged polygon cutoffs)
            fmask = _front_mask(vn, tv)
            attr = mesh.attributes.new("front_mask", "FLOAT", "POINT")
            attr.data.foreach_set("value", fmask.tolist())
            use_front_attr = True

        mesh.materials.append(shading.build_material(
            f"mat{i}", fab.colour,
            subcategory=g.subcategory, tags=g.tags,
            tile_path=tile_path, tile_uv_map=tile_uv_map, tile_uv_scale=tile_uv_scale,
            decals_path=decals_path,
            detail_ao_path=ao_path, detail_bump_path=bump_path, normal_path=norm_path,
            use_front_mask_attr=use_front_attr,
        ))
        mesh.update()
        obj = bpy.data.objects.new(c.name, mesh)
        scene.collection.objects.link(obj)

        if not rigid and len(tv):
            # Subdivide low-poly garments (e.g. crude tee, wool pants, shorts) first,
            # then run ONE single tight push_out pass so layers never double-inflate.
            if len(obj.data.polygons) < 4000:
                sub = obj.modifiers.new("subsurf", "SUBSURF")
                sub.levels = sub.render_levels = 1
                sub.boundary_smooth = "PRESERVE_CORNERS"
                depsgraph = bpy.context.evaluated_depsgraph_get()
                sub_mesh = bpy.data.meshes.new_from_object(obj.evaluated_get(depsgraph))
                obj.modifiers.remove(sub)
                old_data = obj.data
                obj.data = sub_mesh
                bpy.data.meshes.remove(old_data)
            sv, sf = collision.extract_mesh(obj)
            margin = 0.0015 if g.role == "base" else 0.0018
            sv_out = collision.push_out(sv, sf, collider_surfaces, margin=margin, smooth_iters=3)
            obj.data.vertices.foreach_set("co", sv_out.astype(np.float32).ravel())
            obj.data.update()
            collider_surfaces.append(collision.Surface(*collision.extract_mesh(obj)))
        elif g.slot in COLLIDE and len(tv):
            collider_surfaces.append(collision.Surface(*collision.extract_mesh(obj)))
        drawn.append(obj)
        drawn_slots.append(g.slot)

        # Procedural 3D metallic buckle for belts so tucked waists look sharp and unmistakable
        if isinstance(c, Band) and g.subcategory == "belt":
            buckle = c.buckle_geometry()
            if buckle is not None:
                bv, bt, bu = buckle
                bmesh_data = bpy.data.meshes.new(f"{c.name}_buckle")
                bmesh_data.from_pydata(bv.tolist(), [], bt.tolist())
                bmesh_data.polygons.foreach_set("use_smooth", [False] * len(bmesh_data.polygons))
                bmesh_data.uv_layers.new(name="uv").data.foreach_set(
                    "uv", bu[bt.ravel()].astype(np.float32).ravel()
                )
                bmesh_data.materials.append(shading.build_material(
                    f"mat{i}_buckle", (0.76, 0.77, 0.80), subcategory="watch", tags=("metal",),
                ))
                bmesh_data.update()
                bobj = bpy.data.objects.new(f"{c.name}_buckle", bmesh_data)
                scene.collection.objects.link(bobj)
                drawn.append(bobj)
                drawn_slots.append(g.slot)
                drawn_no_occlude.add(bobj.name)

    # 360-degree inner-layer occlusion (skip belt buckle as an occluder so it doesn't
    # punch holes in the belt strap directly behind it, while outer coats still hide both)
    occlude_list = [o for o in drawn if o.name not in drawn_no_occlude]
    collision.hide_covered_360(occlude_list)
    # Also hide belt buckle if completely covered by a later untucked top / closed coat
    for bi, (s, o) in enumerate(zip(drawn_slots, drawn)):
        if o.name in drawn_no_occlude:
            later = [lo for lo in drawn[bi + 1:] if lo.name not in drawn_no_occlude]
            if later:
                collision._hide_under(o, collision._outer_data(later, 0.008), 0.022, 0.030, 0.008, 0.2, is_body=False)
    skin_hiders = [o for s, o in zip(drawn_slots, drawn) if s in HIDE_SKIN_SLOTS]
    collision.hide_body_under(body_obj, skin_hiders)

    scene.render.filepath = os.path.abspath(out_path)
    bpy.ops.render.render(write_still=True)
    if model_path:
        glb.export([body_obj, *drawn], os.path.abspath(model_path))
