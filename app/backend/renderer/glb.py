"""The dressed scene as a GLB, for the app's 3D viewer (turn the mannequin
round, zoom). glTF only carries plain PBR materials (one texture per slot),
while ours mix a colour or pattern tile, print decals, normalised AO, bump
and micro-weave on several UV maps. So each garment gets one non-overlapping
UV map ("bake"): the artist's own UVs, re-packed, when they don't overlap
(islands stay intact, prints get the most texels), else a smart projection.
Cycles bakes the colour there (and the tangent normal when the material has
one), and the material becomes a Principled BSDF with those textures and the
original's roughness / metallic / sheen / coat.
"""
import math
from typing import Optional

import numpy as np

BAKE_SIZE = 1024
DECAL_BAKE_SIZE = 1536     # prints / text stay crisp in <model-viewer>
MAX_NORMAL_SIZE = 768
OVERLAP_MAX = 1.12         # summed / union UV coverage above this = mirrored/stacked UVs
_SCALARS = ("Roughness", "Metallic", "Sheen Weight", "Sheen Roughness", "Coat Weight", "Coat Roughness")


def _only(obj):
    import bpy
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def uv_layout_ok(uv_tris: np.ndarray, area3d: np.ndarray, res: int = 384) -> bool:
    """Whether a UV layout can be baked into as is (after packing): every
    visible face has UV area and the islands barely overlap. `uv_tris`
    (n, 3, 2), `area3d` (n,). Overlap = cell hits summed over triangles /
    cells hit at all, on a `res`^2 raster of the UV bounding box."""
    uv_tris = np.asarray(uv_tris, dtype=np.float64)
    area3d = np.asarray(area3d, dtype=np.float64)
    if len(uv_tris) == 0 or not np.isfinite(uv_tris).all():
        return False
    e1 = uv_tris[:, 1] - uv_tris[:, 0]
    e2 = uv_tris[:, 2] - uv_tris[:, 0]
    auv = 0.5 * np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0])
    lo, hi = uv_tris.reshape(-1, 2).min(0), uv_tris.reshape(-1, 2).max(0)
    span = hi - lo
    if (span <= 1e-9).any():
        return False
    degenerate = auv <= 1e-10 * span.prod()
    if area3d[degenerate].sum() > 1e-3 * max(area3d.sum(), 1e-12):
        return False  # visible faces with no texels
    # fast reject: total UV triangle area exceeds the bounding box -> guaranteed overlap
    if auv[~degenerate].sum() > span.prod() * OVERLAP_MAX:
        return False
    # fast raster overlap check (vectorised sample points on dense meshes, exact scan on small ones)
    pts = (uv_tris[~degenerate] - lo) / span * res - 0.5
    if len(pts) > 3000:
        # 7 barycentric samples per triangle -> occupied UV union area vs summed triangle area
        bary = np.array([[1/3, 1/3, 1/3], [0.7, 0.15, 0.15], [0.15, 0.7, 0.15], [0.15, 0.15, 0.7],
                         [0.45, 0.45, 0.1], [0.45, 0.1, 0.45], [0.1, 0.45, 0.45]])
        samp = np.einsum("sb,nbd->nsd", bary, pts).reshape(-1, 2)
        ix = np.clip(np.round(samp[:, 0]).astype(np.int32), 0, res - 1)
        iy = np.clip(np.round(samp[:, 1]).astype(np.int32), 0, res - 1)
        occ = np.zeros((res, res), dtype=bool)
        occ[iy, ix] = True
        occ_area = float(occ.sum()) * (span.prod() / (res * res))
        return occ_area > 0 and (float(auv[~degenerate].sum()) / occ_area) < OVERLAP_MAX
    hits = np.zeros((res, res), dtype=np.int32)
    for (a, b, c) in pts:
        x0, y0 = np.maximum(np.floor(np.minimum(np.minimum(a, b), c)).astype(int), 0)
        x1, y1 = np.minimum(np.ceil(np.maximum(np.maximum(a, b), c)).astype(int), res - 1)
        if x1 < x0 or y1 < y0:
            continue
        gx, gy = np.meshgrid(np.arange(x0, x1 + 1), np.arange(y0, y1 + 1), indexing="xy")
        # same-sign edge functions = inside (either winding)
        d0 = (b[0] - a[0]) * (gy - a[1]) - (b[1] - a[1]) * (gx - a[0])
        d1 = (c[0] - b[0]) * (gy - b[1]) - (c[1] - b[1]) * (gx - b[0])
        d2 = (a[0] - c[0]) * (gy - c[1]) - (a[1] - c[1]) * (gx - c[0])
        inside = ((d0 >= 0) & (d1 >= 0) & (d2 >= 0)) | ((d0 <= 0) & (d1 <= 0) & (d2 <= 0))
        hits[gy[inside], gx[inside]] += 1
    covered = (hits > 0).sum()
    if covered == 0:
        return False
    return hits.sum() / covered < OVERLAP_MAX


def _native_uv_ok(mesh) -> bool:
    layer = mesh.uv_layers.get("uv")
    if layer is None:
        return False
    mesh.calc_loop_triangles()
    n = len(mesh.loop_triangles)
    if n == 0:
        return False
    loops = np.empty(n * 3, dtype=np.int32)
    mesh.loop_triangles.foreach_get("loops", loops)
    vidx = np.empty(n * 3, dtype=np.int32)
    mesh.loop_triangles.foreach_get("vertices", vidx)
    uv = np.empty(len(mesh.loops) * 2, dtype=np.float32)
    layer.data.foreach_get("uv", uv)
    co = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
    mesh.vertices.foreach_get("co", co)
    uv_tris = uv.reshape(-1, 2)[loops].reshape(n, 3, 2)
    p = co.reshape(-1, 3)[vidx].reshape(n, 3, 3).astype(np.float64)
    a3 = 0.5 * np.linalg.norm(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]), axis=1)
    return uv_layout_ok(uv_tris, a3)


def _ensure_bake_uv(obj) -> str:
    """Adds the "bake" UV map (active): the artist's non-overlapping UVs
    normalised into [0, 1] when they don't overlap, else a smart projection.
    Avoids `bpy.ops.uv.pack_islands` which segfaults in headless bpy 4.2.
    Returns which ("native" / "smart")."""
    import bpy
    mesh = obj.data
    _only(obj)
    native = _native_uv_ok(mesh)
    if native:
        mesh.uv_layers.active = mesh.uv_layers["uv"]
        bake_uv = mesh.uv_layers.new(name="bake", do_init=True)  # copy of "uv"
        mesh.uv_layers.active = bake_uv
        _fit_unit_square(bake_uv)
        return "native"
    bake_uv = mesh.uv_layers.new(name="bake")
    mesh.uv_layers.active = bake_uv
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(66), island_margin=0.006)
    bpy.ops.object.mode_set(mode="OBJECT")
    # EDIT -> OBJECT reallocates CustomData layers: re-fetch by name to avoid dangling pointer
    _fit_unit_square(mesh.uv_layers["bake"])
    return "smart"


def _fit_unit_square(layer, margin: float = 0.004):
    """Safety net: if the bake UVs leave [0, 1] (packing didn't run on
    artist UVs laid out elsewhere), scale them uniformly back inside."""
    uv = np.empty(len(layer.data) * 2, dtype=np.float32)
    layer.data.foreach_get("uv", uv)
    uv = uv.reshape(-1, 2)
    if len(uv) == 0:
        return
    lo, hi = uv.min(0), uv.max(0)
    if lo.min() >= -1e-4 and hi.max() <= 1 + 1e-4:
        return
    s = (1 - 2 * margin) / max(float((hi - lo).max()), 1e-9)
    layer.data.foreach_set("uv", ((uv - lo) * s + margin).astype(np.float32).ravel())


def _principled(mat):
    if mat is None or not mat.use_nodes:
        return None
    return next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)


def _bake_into(mesh, image):
    """Makes `image` the bake target of every material on the mesh."""
    for mat in mesh.materials:
        node = mat.node_tree.nodes.new("ShaderNodeTexImage")
        node.image = image
        node.select = True
        mat.node_tree.nodes.active = node


def _bake(obj, size: Optional[int] = None):
    import bpy
    mesh = obj.data
    if not mesh.polygons or not mesh.materials:
        return
    if size is None:
        size = DECAL_BAKE_SIZE if mesh.uv_layers.get("decal") is not None else BAKE_SIZE
    how = _ensure_bake_uv(obj)

    bsdfs = [b for b in (_principled(m) for m in mesh.materials) if b is not None]
    has_normal = any(b.inputs.get("Normal") is not None and b.inputs["Normal"].is_linked for b in bsdfs)
    scalars = {}  # the front material's, for the baked one
    if bsdfs:
        scalars = {n: bsdfs[0].inputs[n].default_value for n in _SCALARS if bsdfs[0].inputs.get(n) is not None}
    # Cycles' diffuse colour pass is the diffuse closure weight: metallic,
    # sheen, coat and specular layering all scale it down. Bake plain albedo.
    for b in bsdfs:
        for n in ("Metallic", "Sheen Weight", "Coat Weight", "Specular IOR Level", "Transmission Weight"):
            s = b.inputs.get(n)
            if s is not None and not s.is_linked:
                s.default_value = 0.0

    colour = bpy.data.images.new(f"{obj.name}_bake", size, size)
    colour.generated_color = (0.5, 0.5, 0.5, 1.0)
    _bake_into(mesh, colour)
    bpy.ops.object.bake(type="DIFFUSE", pass_filter={"COLOR"}, margin=8, use_clear=True)
    colour.pack()

    normal = None
    if has_normal:
        nsize = min(size // 2, MAX_NORMAL_SIZE)
        normal = bpy.data.images.new(f"{obj.name}_normal", nsize, nsize, is_data=True)
        normal.colorspace_settings.name = "Non-Color"
        normal.generated_color = (0.5, 0.5, 1.0, 1.0)   # flat tangent normal in the gaps
        _bake_into(mesh, normal)
        bpy.ops.object.bake(type="NORMAL", normal_space="TANGENT", margin=8, use_clear=False)
        normal.pack()

    flat = bpy.data.materials.new(f"{obj.name}_flat")
    flat.use_nodes = True
    nodes, links = flat.node_tree.nodes, flat.node_tree.links
    bsdf = _principled(flat)
    for name in _SCALARS:
        dst = bsdf.inputs.get(name)
        if dst is None:
            continue
        if name in scalars:
            dst.default_value = scalars[name]
        elif name == "Roughness":
            dst.default_value = 0.85
    uvm = nodes.new("ShaderNodeUVMap")
    uvm.uv_map = "bake"
    tex = nodes.new("ShaderNodeTexImage")
    tex.image = colour
    links.new(uvm.outputs["UV"], tex.inputs["Vector"])
    links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    if normal is not None:
        ntex = nodes.new("ShaderNodeTexImage")
        ntex.image = normal
        links.new(uvm.outputs["UV"], ntex.inputs["Vector"])
        nmap = nodes.new("ShaderNodeNormalMap")
        nmap.space = "TANGENT"
        nmap.uv_map = "bake"
        links.new(ntex.outputs["Color"], nmap.inputs["Color"])
        links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])
    mesh.materials.clear()
    mesh.materials.append(flat)
    for layer in [layer.name for layer in mesh.uv_layers if layer.name != "bake"]:
        mesh.uv_layers.remove(mesh.uv_layers[layer])
    print(f"[glb] {obj.name}: {how} UVs, colour {size}px"
          + (f", normal {normal.size[0]}px" if normal is not None else ""))


def export(objects, path: str, size: Optional[int] = None) -> None:
    """`objects`: what to export (the body: plain colour, no bake; garments
    are baked). `size`: bake resolution, default BAKE_SIZE (DECAL_BAKE_SIZE
    for garments with prints). Call after the still render: it changes the
    materials."""
    import bpy
    scene = bpy.context.scene
    if scene.render.engine != "CYCLES":
        scene.render.engine = "CYCLES"
    scene.cycles.samples = 1  # colour / normal only: no light paths to sample
    scene.render.bake.use_pass_direct = scene.render.bake.use_pass_indirect = False
    for obj in objects:
        if any(m and m.node_tree and len(m.node_tree.nodes) > 2 for m in obj.data.materials):
            _bake(obj, size)
    for o in bpy.context.view_layer.objects:
        o.select_set(o in objects)
    bpy.ops.export_scene.gltf(
        filepath=path, export_format="GLB", use_selection=True,
        export_cameras=False, export_lights=False,
        export_image_format="JPEG", export_jpeg_quality=90,
    )  # no Draco: the bpy wheel doesn't ship its library
