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
from dataclasses import dataclass, field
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

    def _scale(self, mh_ref: np.ndarray) -> np.ndarray:
        scale = np.ones(3)
        for axis, (a, b, ref) in self.scales.items():
            scale[axis] = abs(mh_ref[a, axis] - mh_ref[b, axis]) / ref
        return scale

    def active_mask(self) -> np.ndarray:
        """Boolean mask of vertices actually used by `self.faces` (split_parts
        keeps all suit vertices in .mhclo/.obj while dropping other parts' faces)."""
        mask = np.zeros(len(self.refs), dtype=bool)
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
        mh = to_mh(body)
        base = (mh[self.refs] * self.weights[:, :, None]).sum(axis=1)
        mh_ref = mh if rest_body is None else to_mh(rest_body)
        scaled = self.offsets * self._scale(mh_ref)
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
        v_rest = self.fit(rest_body)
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
            fb = self.fit(posed_body, rest_body=rest_body)
            out[~valid_ref] = fb[~valid_ref]
        return out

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


SETTLE_FRAMES = 15


def settle(scene, obj, colliders, hold: float = 0.0, subdivide: bool = False):
    """A short cloth simulation on a garment that already sits on the body:
    it pushes the cloth out of the body and the layers below (no clipping)
    and lets it drape. `hold` (0..1) softly pins non-colliding vertices to
    the modelled shape (adaptive: vertices within 8 mm of a collider get
    reduced/zero pin weight so collision repulsion isn't fought by pins).
    `subdivide`: apply 1 level of Catmull-Clark Subsurf to low-poly garments
    (< 4000 faces) before sim to prevent chordal clipping. Returns a static
    copy (the next layer collides with it)."""
    import bmesh
    import bpy
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree

    if subdivide and 0 < len(obj.data.polygons) < 4000:
        sub = obj.modifiers.new("subsurf", "SUBSURF")
        sub.levels = sub.render_levels = 1
        sub.boundary_smooth = "PRESERVE_CORNERS"
        depsgraph = bpy.context.evaluated_depsgraph_get()
        sub_mesh = bpy.data.meshes.new_from_object(obj.evaluated_get(depsgraph))
        obj.modifiers.remove(sub)
        old_data = obj.data
        obj.data = sub_mesh
        bpy.data.meshes.remove(old_data)

    # some garments carry duplicate vertices (seams modelled as two edges at
    # the same spot): springs between them blow the simulation up
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.0005)
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()

    for c in colliders:
        if "collision" not in c.modifiers:
            c.modifiers.new("collision", "COLLISION")
            c.collision.thickness_outer = 0.0025
            c.collision.cloth_friction = 10.0  # sleeves mustn't slide down slanted arms
    mod = obj.modifiers.new("cloth", "CLOTH")
    s = mod.settings
    # Blender's tuned pair (0.3 kg/vertex with stiffness 15): gram-light
    # vertices made the system too stiff for the time step and it exploded.
    # The sim is short, so the weight has no time to drag the cloth down.
    s.quality = 12
    s.mass = 0.3
    s.tension_stiffness = s.compression_stiffness = 15
    s.shear_stiffness = 5
    s.bending_stiffness = 0.5
    s.air_damping = 1.0
    c = mod.collision_settings
    c.use_collision = True
    c.distance_min = 0.003
    c.use_self_collision = False
    if hold > 0:
        depsgraph = bpy.context.evaluated_depsgraph_get()
        trees = [BVHTree.FromObject(col, depsgraph) for col in colliders if len(col.data.polygons)]
        group = obj.vertex_groups.new(name="pin")
        mw = obj.matrix_world
        for v in obj.data.vertices:
            p = mw @ v.co
            dmin = min((tr.find_nearest(p)[3] for tr in trees), default=1.0)
            # ramp pin weight from 0 (within 2 mm of collider) to full `hold` (>= 10 mm)
            t = max(0.0, min(1.0, (dmin - 0.002) / 0.008))
            w = hold * t * t * (3.0 - 2.0 * t)
            if w > 1e-4:
                group.add([v.index], w, "REPLACE")
        s.vertex_group_mass = "pin"
        s.pin_stiffness = 1.0
    # no gravity: the point is only to push cloth out of what's under it
    # (clipping), not to let it slide or fall
    s.effector_weights.gravity = 0.0
    mod.point_cache.frame_start, mod.point_cache.frame_end = 1, SETTLE_FRAMES
    scene.frame_start, scene.frame_end = 1, SETTLE_FRAMES
    for f in range(1, SETTLE_FRAMES + 1):
        scene.frame_set(f)
    depsgraph = bpy.context.evaluated_depsgraph_get()
    mesh = bpy.data.meshes.new_from_object(obj.evaluated_get(depsgraph))
    _carry_small_parts(obj.data, mesh)
    done = bpy.data.objects.new(obj.name + "_settled", mesh)
    scene.collection.objects.link(done)
    bpy.data.objects.remove(obj)
    return done


# ---------------------------------------------------------------- photo texture
# A front flat-lay photo looks like the garment seen from the front in the
# neutral pose: the same landmarks (collar, shoulders, hem, waistband) are
# found on the 3D garment's front projection, so fabric.photo_coords can
# place the photo on it.

def _carry_small_parts(before, after, small: float = 0.2):
    """Buttons, cuffs, pocket flaps (loose parts under `small` of the biggest
    piece) have nothing holding them in the simulation and fly off: move
    them like the nearest bit of the big pieces instead."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree
    n = len(before.vertices)
    if n != len(after.vertices):
        return
    co0, co1 = np.zeros(n * 3), np.zeros(n * 3)
    before.vertices.foreach_get("co", co0)
    after.vertices.foreach_get("co", co1)
    co0, co1 = co0.reshape(-1, 3), co1.reshape(-1, 3)
    e = np.zeros(len(before.edges) * 2, int)
    before.edges.foreach_get("vertices", e)
    e = e.reshape(-1, 2)
    if len(e) == 0:
        return
    _, part = connected_components(coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), shape=(n, n)))
    sizes = np.bincount(part)
    loose = sizes[part] < small * sizes.max()
    if not loose.any() or loose.all():
        return
    # each part moves in one piece, like the cloth nearest its centre: a
    # button on the overlap of two fronts would otherwise stretch between them
    tree, move = cKDTree(co0[~loose]), co1[~loose] - co0[~loose]
    for i in np.unique(part[loose]):
        sel = part == i
        co1[sel] = co0[sel] + move[tree.query(co0[sel].mean(axis=0))[1]]
    after.vertices.foreach_set("co", co1.ravel())
    after.update()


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


def material(name, colour, tile_path=None, decals_path=None, detail_path=None):
    """Legacy material helper kept for compatibility; see shading.build_material."""
    import bpy
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    bsdf = nodes["Principled BSDF"]
    bsdf.inputs["Roughness"].default_value = 0.85

    def image(path, uv_map, extension, non_colour=False):
        tex = nodes.new("ShaderNodeTexImage")
        tex.image = bpy.data.images.load(path)
        if non_colour:
            tex.image.colorspace_settings.name = "Non-Color"
        tex.extension = extension
        uvm = nodes.new("ShaderNodeUVMap")
        uvm.uv_map = uv_map
        links.new(uvm.outputs["UV"], tex.inputs["Vector"])
        return tex

    if tile_path:
        base_out = image(tile_path, "tile", "REPEAT").outputs["Color"]
    else:
        base = nodes.new("ShaderNodeRGB")
        base.outputs[0].default_value = (*[c ** 2.2 for c in colour], 1)
        base_out = base.outputs[0]
    if decals_path:
        dec = image(decals_path, "decal", "CLIP")
        over = nodes.new("ShaderNodeMixRGB")
        links.new(dec.outputs["Alpha"], over.inputs["Fac"])
        links.new(base_out, over.inputs["Color1"])
        links.new(dec.outputs["Color"], over.inputs["Color2"])
        base_out = over.outputs["Color"]
    if detail_path:
        bw = nodes.new("ShaderNodeRGBToBW")
        links.new(image(detail_path, "uv", "REPEAT", non_colour=True).outputs["Color"], bw.inputs["Color"])
        norm = nodes.new("ShaderNodeMath")
        norm.operation = "MULTIPLY"
        norm.inputs[1].default_value = 1.6
        links.new(bw.outputs["Val"], norm.inputs[0])
        mix = nodes.new("ShaderNodeMixRGB")
        mix.blend_type = "MULTIPLY"
        mix.inputs["Fac"].default_value = 0.7
        links.new(base_out, mix.inputs["Color1"])
        links.new(norm.outputs["Value"], mix.inputs["Color2"])
        base_out = mix.outputs["Color"]
    links.new(base_out, bsdf.inputs["Base Color"])
    return mat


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
    print("mhclo.py self-tests passed")
