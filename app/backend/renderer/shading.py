"""Garment shading for the 3D outfit render (Blender 4.2, Cycles).

The MakeHuman diffuse texture used to be multiplied straight into the photo
colour (luminance x 1.6), which blackened dark assets (jean shorts average
0.09) and blew out white ones. Here it only contributes *relative* detail:

- `prepare_detail_maps` turns it into a normalised AO/seam map (neutral = 1.0
  multiplier on average, whatever the texture's brightness) and a high-pass
  height map for bump, both with neutral UV padding so filtering at island
  borders never bleeds dark halos; plus the asset's own normal map if shipped.
- `pbr_params` picks roughness / sheen / coat / micro-weave from the CLIP
  material tag and the subcategory.
- `compute_tile_uv_scale` sizes a repeating pattern tile on the native "uv"
  map at its real-world size.
- `build_material` wires it all into a Principled BSDF.

numpy + Pillow only at import time (scipy used when present); `bpy` is
imported inside `build_material` so the rest is testable anywhere:
`python -m app.backend.renderer.shading`.
"""
import hashlib
import os
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Dict, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

from app.backend.common import layering

MAX_DETAIL_SIDE = 2048     # detail maps are processed / written at most this big
NEUTRAL = 0.5              # encoded value meaning "no change" in both maps
# Blender reads an 8-bit map as byte/255: 128 -> 0.50196. Adding 127/255
# instead of 0.5 makes the neutral byte decode to exactly 1.0.
AO_DECODE_OFFSET = 127.0 / 255.0


# ------------------------------------------------------------- colour

def srgb_to_linear(rgb):
    """IEC 61966-2-1 sRGB transfer function (exact, not c ** 2.2).
    Accepts a scalar, a sequence (returns a tuple) or an ndarray."""
    a = np.asarray(rgb, dtype=np.float64)
    lin = np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)
    if np.isscalar(rgb) or a.ndim == 0:
        return float(lin)
    if isinstance(rgb, np.ndarray):
        return lin
    return tuple(float(v) for v in lin)


# ------------------------------------------------------------- detail maps

def _blur(img: np.ndarray, sigma: float) -> np.ndarray:
    """Gaussian blur with zero padding (so normalised convolution handles the
    image border like any other invalid pixel)."""
    try:
        from scipy.ndimage import gaussian_filter
        return gaussian_filter(img, sigma, mode="constant", cval=0.0, truncate=3.0)
    except ImportError:
        pass
    r = int(3.0 * sigma + 0.5)
    x = np.arange(-r, r + 1, dtype=np.float64)
    k = np.exp(-0.5 * (x / sigma) ** 2)
    k /= k.sum()
    out = img.astype(np.float64)
    for axis in (0, 1):
        n = out.shape[axis]
        nfft = int(np.ceil((n + 2 * r) / 64.0)) * 64   # no circular wrap
        spec = np.fft.rfft(out, nfft, axis=axis)
        kf = np.fft.rfft(k, nfft)
        kf = kf[:, None] if axis == 0 else kf[None, :]
        full = np.fft.irfft(spec * kf, nfft, axis=axis)
        out = np.take(full, np.arange(r, r + n), axis=axis)
    return out


def _local_mean(gray: np.ndarray, valid: np.ndarray, sigma: float) -> np.ndarray:
    """Mean of `gray` over the valid pixels around each pixel (normalised
    convolution): UV padding never drags island borders dark."""
    w = valid.astype(np.float64)
    num = _blur(gray * w, sigma)
    den = _blur(w, sigma)
    return num / np.maximum(den, 1e-6)


def _sibling_normal_map(detail_path: str) -> Optional[str]:
    """The `normalmapTexture` named by an .mhmat next to the texture, if that
    file really exists (several assets name one they don't ship)."""
    folder = Path(detail_path).parent
    mhmats = sorted(folder.glob("*.mhmat"))
    # prefer the .mhmat whose diffuseTexture is this very file
    def uses_this(p):
        try:
            return any(l.split(None, 1)[0] == "diffuseTexture" and
                       Path(l.split(None, 1)[1].strip()).name == Path(detail_path).name
                       for l in p.read_text(errors="ignore").splitlines() if l.strip())
        except (OSError, IndexError):
            return False
    mhmats.sort(key=lambda p: not uses_this(p))
    for mat in mhmats:
        try:
            lines = mat.read_text(errors="ignore").splitlines()
        except OSError:
            continue
        for line in lines:
            parts = line.strip().split(None, 1)
            if len(parts) == 2 and parts[0] == "normalmapTexture":
                cand = folder / Path(parts[1].strip()).name
                if cand.is_file():
                    return str(cand)
    return None


def _load_gray(path: str) -> Tuple[np.ndarray, Optional[np.ndarray]]:
    """Grayscale [0, 1] (Rec. 709 weights on the stored values) and the alpha
    channel if any."""
    im = Image.open(path)
    im.load()
    if max(im.size) > MAX_DETAIL_SIDE:
        f = MAX_DETAIL_SIDE / max(im.size)
        im = im.resize((max(1, round(im.size[0] * f)), max(1, round(im.size[1] * f))), Image.LANCZOS)
    alpha = None
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        rgba = np.asarray(im.convert("RGBA"), dtype=np.float64) / 255.0
        alpha = rgba[..., 3]
        rgb = rgba[..., :3]
    else:
        rgb = np.asarray(im.convert("RGB"), dtype=np.float64) / 255.0
    gray = rgb @ np.array([0.2126, 0.7152, 0.0722])
    return gray, alpha


def _save8(arr: np.ndarray, path: str) -> str:
    Image.fromarray(np.clip(np.round(arr * 255.0), 0, 255).astype(np.uint8), mode="L").save(path)
    return path


def prepare_detail_maps(detail_path: Optional[str], out_dir: str, prefix: str
                        ) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """(ao_path, bump_path, normal_path) for a MakeHuman diffuse texture.

    ao: 8-bit, encoded = ao_mult - 0.5 (neutral 128), decode with
        `+ AO_DECODE_OFFSET`. Averages a 1.0 multiplier over the texture.
    bump: 8-bit high-pass height, neutral 0.5.
    normal: the asset's own tangent normal map, when the file exists.
    Flat / blank textures give (None, None, normal_path)."""
    if not detail_path or not os.path.isfile(detail_path):
        return None, None, None
    normal_path = _sibling_normal_map(detail_path)
    gray, alpha = _load_gray(detail_path)
    h, w = gray.shape

    valid = gray > 0.02
    if valid.mean() >= 0.95:     # no black UV padding: everything counts
        valid = np.ones_like(valid)
    if alpha is not None and (alpha < 0.5).any() and (alpha >= 0.5).mean() > 0.01:
        valid &= alpha >= 0.5    # transparent padding is padding too
    if valid.sum() < 16 or gray[valid].std() < 0.015:
        return None, None, normal_path

    # --- AO / seams: ratio to the local mean, compressed around 1.0
    sigma_ao = max(8.0, min(h, w) / 36.0)
    mean_ao = _local_mean(gray, valid, sigma_ao)
    ratio = gray / np.maximum(mean_ao, 0.06)
    ao_mult = np.clip(1.0 + (ratio - 1.0) * 0.40, 0.72, 1.15)
    m = ao_mult[valid].mean()    # recentre: clipping is asymmetric
    ao_mult = np.clip(ao_mult / m, 0.72, 1.15)
    ao = np.where(valid, np.clip(ao_mult - 0.5, 0.0, 1.0), NEUTRAL)

    # --- bump: high-pass height. Dark assets have proportionally smaller
    # swings, so their contrast is lifted (up to 3x) to give similar relief.
    sigma_bump = max(3.0, min(h, w) / 90.0)
    mean_b = _local_mean(gray, valid, sigma_bump)
    gain = 2.2 * float(np.clip(0.35 / max(gray[valid].mean(), 1e-3), 1.0, 3.0))
    hp = np.where(valid, np.clip(NEUTRAL + (gray - mean_b) * gain, 0.0, 1.0), NEUTRAL)

    os.makedirs(out_dir, exist_ok=True)
    ao_path = _save8(ao, os.path.join(out_dir, f"{prefix}_ao.png"))
    bump_path = _save8(hp, os.path.join(out_dir, f"{prefix}_bump.png"))
    return ao_path, bump_path, normal_path


@lru_cache(maxsize=256)
def detail_maps(detail_path: Optional[str]) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """`prepare_detail_maps`, once per process for each garment texture: they
    ship with the image and never change, and the 2048 px blurs are slow. One
    fixed folder, so restarts overwrite the maps instead of piling them up."""
    if not detail_path:
        return None, None, None
    out_dir = os.path.join(tempfile.gettempdir(), "dress-me-up-detail-maps")
    return prepare_detail_maps(detail_path, out_dir, hashlib.sha1(detail_path.encode()).hexdigest()[:12])


# ------------------------------------------------------------- PBR presets

_BASE = dict(roughness=0.85, sheen=0.30, sheen_roughness=0.50, coat=0.0, coat_roughness=0.30,
             metallic=0.0, micro_bump_scale=450.0, micro_bump_strength=0.06, detail_strength=0.85)

PRESETS: Dict[str, dict] = {
    "leather":  dict(roughness=0.40, sheen=0.0, coat=0.30, coat_roughness=0.30,
                     micro_bump_scale=900.0, micro_bump_strength=0.04, detail_strength=0.75),
    "polished": dict(roughness=0.35, sheen=0.0, coat=0.35, coat_roughness=0.20,   # dress shoes, heels
                     micro_bump_scale=1200.0, micro_bump_strength=0.02, detail_strength=0.70),
    "suede":    dict(roughness=0.95, sheen=0.60, sheen_roughness=0.35,
                     micro_bump_scale=1200.0, micro_bump_strength=0.06, detail_strength=0.80),
    "denim":    dict(roughness=0.84, sheen=0.25, micro_bump_scale=500.0, micro_bump_strength=0.10,
                     detail_strength=0.90),
    "knit":     dict(roughness=0.92, sheen=0.50, sheen_roughness=0.45, micro_bump_scale=320.0,
                     micro_bump_strength=0.12, detail_strength=1.00),
    "wool":     dict(roughness=0.92, sheen=0.48, sheen_roughness=0.40, micro_bump_scale=380.0,
                     micro_bump_strength=0.10, detail_strength=0.95),
    "suiting":  dict(roughness=0.80, sheen=0.32, sheen_roughness=0.40, micro_bump_scale=800.0,  # woven wool
                     micro_bump_strength=0.04, detail_strength=0.90),
    "cotton":   dict(roughness=0.80, sheen=0.35, micro_bump_scale=650.0, micro_bump_strength=0.05,
                     detail_strength=0.85),
    "fleece":   dict(roughness=0.90, sheen=0.45, sheen_roughness=0.45, micro_bump_scale=500.0,
                     micro_bump_strength=0.07, detail_strength=0.90),
    "canvas":   dict(roughness=0.86, sheen=0.20, micro_bump_scale=400.0, micro_bump_strength=0.09,
                     detail_strength=0.90),
    "silk":     dict(roughness=0.55, sheen=0.60, sheen_roughness=0.25, micro_bump_scale=900.0,
                     micro_bump_strength=0.02, detail_strength=0.80),
    "synthetic": dict(roughness=0.60, sheen=0.30, coat=0.10, coat_roughness=0.40,
                      micro_bump_scale=900.0, micro_bump_strength=0.03, detail_strength=0.80),
    "plastic":  dict(roughness=0.15, sheen=0.0, coat=0.50, coat_roughness=0.05,
                     micro_bump_scale=0.0, micro_bump_strength=0.0, detail_strength=0.50),
    "fur":      dict(roughness=1.0, sheen=0.80, sheen_roughness=0.60, micro_bump_scale=180.0,
                     micro_bump_strength=0.35, detail_strength=0.80),
    "rubber":   dict(roughness=0.32, sheen=0.0, coat=0.25, coat_roughness=0.25,
                     micro_bump_scale=0.0, micro_bump_strength=0.0, detail_strength=0.60),
    "metal":    dict(roughness=0.25, sheen=0.0, metallic=0.90, micro_bump_scale=0.0,
                     micro_bump_strength=0.0, detail_strength=0.50),
}

# Both tables are read down the family (layering.lineage): a type that isn't
# listed has its parent's material.
# hard materials the photo tag must not override (CLIP says "leather" for a watch strap...)
_FIXED = {"glasses": "plastic", "sunglasses": "plastic", "watch": "metal", "necklace": "metal",
          "bracelet": "metal", "leather_jacket": "leather", "denim_jacket": "denim",
          "jeans": "denim", "sweater": "knit", "beanie": "knit", "cardigan": "knit",
          "belt": "leather", "dress_shoes": "polished", "heels": "polished",
          "leather_trousers": "leather", "leather_leggings": "leather", "leather_skirt": "leather",
          "leather_gloves": "leather", "biker_jacket": "leather", "suede_jacket": "suede",
          "shearling_jacket": "suede", "chukka_boots": "suede", "sheepskin_boots": "suede", "skate_shoes": "suede",
          "denim_shorts": "denim", "denim_skirt": "denim", "denim_shirt": "denim", "overalls": "denim",
          "short_sleeve_sweater": "knit", "sweater_dress": "knit", "knit_polo": "knit", "knit_tie": "knit",
          "knit_gloves": "knit", "leg_warmers": "knit", "faux_fur_coat": "fur", "teddy_coat": "fur",
          "trapper_hat": "fur", "earmuffs": "fur", "rain_boots": "rubber", "clogs": "rubber", "slides": "rubber",
          "flip_flops": "rubber", "wetsuit": "rubber", "fitness_band": "rubber", "ski_goggles": "plastic",
          "silk_scarf": "silk", "satin_bomber": "silk", "slip_dress": "silk", "slip_skirt": "silk",
          "silk_blouse": "silk", "cummerbund": "silk", "chain_belt": "metal", "fabric_belt": "canvas",
          "wristband": "fleece", "ring": "metal", "anklet": "metal", "earrings": "metal", "brooch": "metal",
          "bike_helmet": "plastic", "riding_helmet": "plastic", "motorcycle_helmet": "plastic", "swim_goggles": "plastic",
          "headphones": "plastic", "suitcase": "plastic", "swim_cap": "rubber", "veil": "silk", "chef_hat": "cotton",
          "santa_hat": "fleece", "balaclava": "knit",
          "choker": "leather", "beaded_bracelet": "plastic", "beret": "wool"}
# defaults when the photo has no material tag
_DEFAULT = {
    "tank_top": "cotton", "undershirt": "cotton", "t_shirt": "cotton", "shirt": "cotton",
    "polo": "cotton", "blouse": "silk", "hoodie": "fleece", "sweatshirt": "fleece",
    "blazer": "suiting", "jacket": "canvas", "bomber": "synthetic", "gilet": "synthetic",
    "coat": "suiting", "parka": "synthetic", "trench": "canvas", "puffer": "synthetic",
    "tights": "synthetic", "leggings": "synthetic", "trousers": "suiting", "chinos": "cotton",
    "sweatpants": "fleece", "shorts": "cotton", "skirt": "cotton", "dress": "silk",
    "jumpsuit": "cotton", "socks": "knit", "sneakers": "synthetic", "boots": "leather",
    "loafers": "leather", "sandals": "leather", "hat": "wool", "cap": "cotton",
    "tie": "silk", "bow_tie": "silk", "scarf": "wool", "gloves": "leather",
    "bag": "leather", "backpack": "canvas",
    "henley": "cotton", "peasant_blouse": "cotton", "lace_top": "cotton", "compression_top": "synthetic",
    "racerback": "synthetic", "sports_jersey": "synthetic", "bra": "synthetic", "underwear": "cotton",
    "swimsuit": "synthetic", "bikini": "synthetic", "corset": "silk",
    "fleece_jacket": "fleece", "fleece_vest": "fleece", "track_jacket": "synthetic", "varsity_jacket": "wool",
    "windbreaker": "synthetic", "rain_jacket": "synthetic", "quilted_jacket": "synthetic", "softshell": "synthetic",
    "ski_jacket": "synthetic", "shacket": "wool", "waistcoat": "suiting", "utility_vest": "canvas",
    "peacoat": "wool", "duffle_coat": "wool", "bathrobe": "fleece", "raincoat": "synthetic", "poncho": "wool",
    "kimono": "silk", "linen_trousers": "canvas", "corduroys": "fleece", "corduroy_jacket": "fleece",
    "culottes": "cotton", "capri_pants": "cotton", "harem_pants": "cotton", "cargo_pants": "canvas",
    "work_pants": "canvas", "hiking_pants": "synthetic", "track_pants": "synthetic", "ski_pants": "synthetic",
    "pajama_pants": "cotton", "running_shorts": "synthetic", "basketball_shorts": "synthetic",
    "swim_shorts": "synthetic", "tailored_shorts": "suiting", "kilt": "wool", "pencil_skirt": "suiting",
    "sundress": "cotton", "shirt_dress": "cotton", "t_shirt_dress": "cotton", "pinafore": "cotton",
    "nightgown": "cotton", "onesie": "fleece", "canvas_shoes": "canvas", "espadrilles": "canvas",
    "slippers": "wool", "snow_boots": "synthetic", "panama_hat": "canvas", "sun_hat": "canvas",
    "bucket_hat": "cotton", "flat_cap": "wool", "turban": "cotton", "bandana": "cotton", "neck_warmer": "fleece",
    "ski_gloves": "synthetic", "mittens": "knit", "fingerless_gloves": "knit", "tote_bag": "canvas",
    "messenger_bag": "canvas", "duffel_bag": "canvas", "belt_bag": "synthetic", "pocket_square": "silk",
    "suspenders": "canvas", "face_mask": "cotton", "headband": "cotton", "hair_clip": "plastic",
    "umbrella": "synthetic",
    "shopping_bag": "canvas", "ski_suit": "synthetic", "tennis_dress": "synthetic", "kaftan": "cotton",
    "sundress": "cotton", "tennis_shoes": "synthetic", "cycling_shoes": "synthetic", "opera_gloves": "silk",
}
_TAILORED = {"blazer", "coat", "trousers", "trench", "jacket"}
_MATERIAL_TAGS = ("leather", "denim", "knit", "wool", "cotton", "suede", "canvas")


def material_preset(subcategory: Optional[str], tags: Sequence[str] = ()) -> str:
    """Name of the PRESETS entry for a garment."""
    sub = (subcategory or "").lower()
    family = layering.lineage(sub)
    own = next((t for t in family if t in _FIXED or t in _DEFAULT), None)
    if own in _FIXED:
        return _FIXED[own]
    tagset = {t.lower() for t in tags or ()}
    for t in _MATERIAL_TAGS:
        if t in tagset:
            if t == "wool" and _TAILORED & set(family):
                return "suiting"
            if t == "leather" and layering.family(sub) in ("boots", "loafers", "sneakers", "sandals"):
                return "leather"
            return t
    return _DEFAULT.get(own, "cotton" if sub else "base")


def pbr_params(subcategory: Optional[str], tags: Sequence[str] = ()) -> dict:
    """{roughness, sheen, sheen_roughness, coat, coat_roughness, metallic,
    micro_bump_scale, micro_bump_strength, detail_strength}"""
    out = dict(_BASE)
    out.update(PRESETS.get(material_preset(subcategory, tags), {}))
    return out


# ------------------------------------------------------------- tile scale

def compute_tile_uv_scale(verts: np.ndarray, tri_verts: np.ndarray, uvs: np.ndarray,
                          tri_uvs: np.ndarray, tile_world_size_m: Tuple[float, float]
                          ) -> Optional[Tuple[float, float]]:
    """Mapping scale for a tile of `tile_world_size_m` (w, h) metres repeated
    on the native UVs: (m_per_u / tile_w, m_per_v / tile_h), with metres per
    UV unit = area-weighted median of sqrt(area_3d / area_uv) over the
    non-degenerate triangles. None if the UVs are degenerate."""
    verts = np.asarray(verts, dtype=np.float64)
    uvs = np.asarray(uvs, dtype=np.float64)
    tv = np.asarray(tri_verts, dtype=np.int64).reshape(-1, 3)
    tu = np.asarray(tri_uvs, dtype=np.int64).reshape(-1, 3)
    if len(tv) == 0 or len(tv) != len(tu):
        return None
    p = verts[tv]
    a3 = 0.5 * np.linalg.norm(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]), axis=1)
    q = uvs[tu][..., :2]
    e1, e2 = q[:, 1] - q[:, 0], q[:, 2] - q[:, 0]
    auv = 0.5 * np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0])
    ok = (auv > 1e-8) & (a3 > 1e-8)
    if ok.sum() == 0:
        return None
    s = np.sqrt(a3[ok] / auv[ok])
    wts = a3[ok]
    order = np.argsort(s)
    cum = np.cumsum(wts[order])
    m_per_uv = float(s[order][np.searchsorted(cum, 0.5 * cum[-1])])
    tw, th = tile_world_size_m
    if not (m_per_uv > 0 and tw > 0 and th > 0):
        return None
    return m_per_uv / tw, m_per_uv / th


# ------------------------------------------------------------- Blender material

def build_material(name, colour, subcategory=None, tags=(), tile_path=None, tile_uv_map="uv",
                   tile_uv_scale=(1.0, 1.0), decals_path=None, detail_ao_path=None,
                   detail_bump_path=None, normal_path=None, use_front_mask_attr=False):
    """Principled BSDF: base (`colour`, sRGB 0..1, or `tile_path` repeated on
    `tile_uv_map` x `tile_uv_scale`), prints over it (`decals_path`, UV map
    "decal", clipped, faded to the front), times the normalised AO (UV "uv"),
    with normal map / detail bump / procedural micro-weave on the normal and
    PBR scalars from `pbr_params(subcategory, tags)`."""
    import bpy
    prm = pbr_params(subcategory, tags)
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    bsdf = next(n for n in nodes if n.type == "BSDF_PRINCIPLED")

    def put(socket_name, value):
        s = bsdf.inputs.get(socket_name)
        if s is not None:
            s.default_value = value

    put("Roughness", prm["roughness"])
    put("Metallic", prm["metallic"])
    put("Sheen Weight", prm["sheen"])
    put("Sheen Roughness", prm["sheen_roughness"])
    put("Coat Weight", prm["coat"])
    put("Coat Roughness", prm["coat_roughness"])

    uv_nodes = {}

    def uv(map_name):
        if map_name not in uv_nodes:
            n = nodes.new("ShaderNodeUVMap")
            n.uv_map = map_name
            uv_nodes[map_name] = n
        return uv_nodes[map_name].outputs["UV"]

    def image(path, vector, extension, non_colour=False):
        tex = nodes.new("ShaderNodeTexImage")
        tex.image = bpy.data.images.load(path, check_existing=True)
        if non_colour:
            tex.image.colorspace_settings.name = "Non-Color"
        tex.extension = extension
        links.new(vector, tex.inputs["Vector"])
        return tex

    def math(op, a, b):
        n = nodes.new("ShaderNodeMath")
        n.operation = op
        for i, v in enumerate((a, b)):
            if isinstance(v, (int, float)):
                n.inputs[i].default_value = float(v)
            else:
                links.new(v, n.inputs[i])
        return n.outputs["Value"]

    # --- base colour
    base_out = None
    if tile_path:
        mapping = nodes.new("ShaderNodeMapping")
        mapping.vector_type = "POINT"
        mapping.inputs["Scale"].default_value = (float(tile_uv_scale[0]), float(tile_uv_scale[1]), 1.0)
        links.new(uv(tile_uv_map), mapping.inputs["Vector"])
        base_out = image(tile_path, mapping.outputs["Vector"], "REPEAT").outputs["Color"]
    elif decals_path or detail_ao_path:
        rgb = nodes.new("ShaderNodeRGB")
        rgb.outputs[0].default_value = (*srgb_to_linear(tuple(colour[:3])), 1.0)
        base_out = rgb.outputs[0]
    else:  # one plain colour: no nodes, so glb.py needs no baked texture for it
        put("Base Color", (*srgb_to_linear(tuple(colour[:3])), 1.0))

    # --- prints, faded smoothly to the front
    if decals_path:
        dec = image(decals_path, uv("decal"), "CLIP")
        if use_front_mask_attr:
            attr = nodes.new("ShaderNodeAttribute")
            attr.attribute_type = "GEOMETRY"
            attr.attribute_name = "front_mask"
            front = attr.outputs["Fac"]
        else:  # camera at -y: front-facing normals have y < 0
            geo = nodes.new("ShaderNodeNewGeometry")
            sep = nodes.new("ShaderNodeSeparateXYZ")
            links.new(geo.outputs["Normal"], sep.inputs[0])
            rng = nodes.new("ShaderNodeMapRange")
            rng.data_type = "FLOAT"
            rng.clamp = True
            links.new(sep.outputs["Y"], rng.inputs[0])
            for i, v in ((1, -0.05), (2, -0.40), (3, 0.0), (4, 1.0)):  # From Min/Max, To Min/Max
                rng.inputs[i].default_value = v
            front = rng.outputs[0]
        over = nodes.new("ShaderNodeMixRGB")
        links.new(math("MULTIPLY", dec.outputs["Alpha"], front), over.inputs["Fac"])
        links.new(base_out, over.inputs["Color1"])
        links.new(dec.outputs["Color"], over.inputs["Color2"])
        base_out = over.outputs["Color"]

    # --- normalised AO / seams (neutral byte -> exactly 1.0)
    if detail_ao_path:
        ao = image(detail_ao_path, uv("uv"), "REPEAT", non_colour=True)
        mul = nodes.new("ShaderNodeMixRGB")
        mul.blend_type = "MULTIPLY"
        mul.inputs["Fac"].default_value = prm["detail_strength"]
        links.new(base_out, mul.inputs["Color1"])
        links.new(math("ADD", ao.outputs["Color"], AO_DECODE_OFFSET), mul.inputs["Color2"])
        base_out = mul.outputs["Color"]
    if base_out is not None:
        links.new(base_out, bsdf.inputs["Base Color"])

    # --- normal: asset normal map -> detail bump -> micro-weave
    normal = None
    if normal_path:
        nt = image(normal_path, uv("uv"), "REPEAT", non_colour=True)
        nm = nodes.new("ShaderNodeNormalMap")
        nm.space = "TANGENT"
        nm.uv_map = "uv"
        nm.inputs["Strength"].default_value = 1.0
        links.new(nt.outputs["Color"], nm.inputs["Color"])
        normal = nm.outputs["Normal"]
    if detail_bump_path:
        bt = image(detail_bump_path, uv("uv"), "REPEAT", non_colour=True)
        bump = nodes.new("ShaderNodeBump")
        # Dial down asset-derived bump on patterned tiles (avoids MakeHuman's baked
        # jacquard/paisley ghosting over crisp user stripes/plaids)
        b_scale = 0.15 if tile_path else 0.40
        bump.inputs["Strength"].default_value = min(0.50, b_scale * prm["detail_strength"])
        bump.inputs["Distance"].default_value = 0.002   # metres of relief per unit height
        links.new(bt.outputs["Color"], bump.inputs["Height"])
        if normal is not None:
            links.new(normal, bump.inputs["Normal"])
        normal = bump.outputs["Normal"]
    if prm["micro_bump_strength"] > 0 and prm["micro_bump_scale"] > 0:
        tc = nodes.new("ShaderNodeTexCoord")
        noise = nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = prm["micro_bump_scale"]
        noise.inputs["Detail"].default_value = 2.0
        noise.inputs["Roughness"].default_value = 0.5
        links.new(tc.outputs["Object"], noise.inputs["Vector"])
        mb = nodes.new("ShaderNodeBump")
        mb.inputs["Strength"].default_value = prm["micro_bump_strength"]
        mb.inputs["Distance"].default_value = 0.0015
        links.new(noise.outputs["Fac"], mb.inputs["Height"])
        if normal is not None:
            links.new(normal, mb.inputs["Normal"])
        normal = mb.outputs["Normal"]
    if normal is not None:
        links.new(normal, bsdf.inputs["Normal"])
    return mat


# ------------------------------------------------------------- self-test

if __name__ == "__main__":
    import tempfile
    import time

    root = Path(__file__).resolve().parents[2] / "infra" / "clothes"
    out = tempfile.mkdtemp()
    cases = {
        "jean_shorts": "punkduck_female_short_jeans/shortjeans.png",
        "shirt": "elvs_male_shirt_untucked_bd1/shirttietex1.png",
        "crude_tshirt_female": "joepal_crude_t-shirt_female/CrudeFemaleTshirtDiffuse.png",
        "wool_pants": "toigo_wool_pants/Pants_wool.png",
        "hoodie": "elvs_hooded_sweat_jacket1/hoodietex1.png",
    }
    for key, rel in cases.items():
        t = time.time()
        ao, bump, nrm = prepare_detail_maps(str(root / rel), out, key)
        assert ao and bump, (key, ao, bump)
        a = np.asarray(Image.open(ao), dtype=np.float64) / 255.0
        b = np.asarray(Image.open(bump), dtype=np.float64) / 255.0
        g, al = _load_gray(str(root / rel))
        v = g > 0.02
        if v.mean() >= 0.95:
            v = np.ones_like(v)
        if al is not None and (al < 0.5).any() and (al >= 0.5).mean() > 0.01:
            v &= al >= 0.5
        mean_ao = a[v].mean()
        print(f"{key:20s} ao mean {mean_ao:.4f} [{a[v].min():.2f},{a[v].max():.2f}] "
              f"(decoded x{mean_ao + AO_DECODE_OFFSET:.4f}) bump std {b[v].std():.3f} "
              f"pad ao {a[~v].mean() if (~v).any() else float('nan'):.3f} normal {nrm} {time.time() - t:.2f}s")
        assert 0.47 <= mean_ao <= 0.53, (key, mean_ao)
        assert (~v).sum() == 0 or abs(a[~v].mean() - 128 / 255) < 1e-6
    assert prepare_detail_maps(str(root / "spamrakuen_tbm_glasses_frames_01/TBM_Glasses_Frames_01.png"),
                               out, "glasses") == (None, None, None)
    assert prepare_detail_maps(None, out, "x") == (None, None, None)
    assert detail_maps(None) == (None, None, None)
    hoodie = str(root / cases["hoodie"])
    first = detail_maps(hoodie)
    assert all(os.path.isfile(p) for p in first[:2])
    t = time.time()
    assert detail_maps(hoodie) is first and time.time() - t < 0.01, "detail maps not cached"
    print("detail maps ok")

    quad_v = np.array([[0, 0, 0], [0.5, 0, 0], [0.5, 0, 0.5], [0, 0, 0.5]], float)
    quad_uv = np.array([[0, 0], [1, 0], [1, 1], [0, 1]], float)
    tris = np.array([[0, 1, 2], [0, 2, 3]])
    sc = compute_tile_uv_scale(quad_v, tris, quad_uv, tris, (0.1, 0.1))
    assert sc is not None and np.allclose(sc, (5.0, 5.0)), sc
    assert np.allclose(compute_tile_uv_scale(quad_v, tris, quad_uv, tris, (0.1, 0.25)), (5.0, 2.0))
    assert compute_tile_uv_scale(quad_v, tris, np.zeros((4, 2)), tris, (0.1, 0.1)) is None
    print("tile scale ok:", sc)

    p = {k: pbr_params(*k) for k in [("leather_jacket", ()), ("jacket", ("leather",)), ("sweater", ()),
                                      ("t_shirt", ("cotton",)), ("jeans", ()), ("sunglasses", ("leather",)),
                                      ("dress_shoes", ()), ("watch", ()), ("blazer", ("wool",)), (None, ())]}
    for k, v in p.items():
        print(k, material_preset(*k), {kk: round(vv, 2) for kk, vv in v.items()})
    lea, kni, cot, den, sun = (p[("leather_jacket", ())], p[("sweater", ())], p[("t_shirt", ("cotton",))],
                               p[("jeans", ())], p[("sunglasses", ("leather",))])
    assert p[("jacket", ("leather",))] == lea
    assert 0.35 <= lea["roughness"] <= 0.42 and 0.25 <= lea["coat"] <= 0.35 and lea["sheen"] == 0
    assert sun["roughness"] <= 0.2 and sun["coat"] >= 0.45 and sun["micro_bump_strength"] == 0
    assert kni["roughness"] >= 0.9 and kni["sheen"] >= 0.45 and kni["micro_bump_scale"] == 320
    assert cot["roughness"] == 0.80 and cot["micro_bump_scale"] == 650
    assert den["micro_bump_scale"] == 500 and den["micro_bump_strength"] == 0.10
    assert len({tuple(sorted(d.items())) for d in (lea, kni, cot, den, sun)}) == 5
    assert set(lea) == set(_BASE)
    known = set(layering.SUBCATEGORIES)
    assert not (set(_FIXED) | set(_DEFAULT) | _TAILORED) - known, (set(_FIXED) | set(_DEFAULT)) - known
    assert not set(_FIXED) & set(_DEFAULT) and {*_FIXED.values(), *_DEFAULT.values()} <= set(PRESETS)
    assert all(any(t in _FIXED or t in _DEFAULT for t in layering.lineage(k)) for k in known)
    assert material_preset("turtleneck") == "knit" and material_preset("skinny_jeans", ("leather",)) == "denim"
    assert material_preset("fleece_jacket") == "fleece" and material_preset("chino_shorts", ("canvas",)) == "canvas"
    assert material_preset("suit_trousers", ("wool",)) == "suiting" and material_preset("biker_jacket") == "leather"
    print("pbr ok")

    assert srgb_to_linear(0.0) == 0.0 and abs(srgb_to_linear(1.0) - 1.0) < 1e-12
    assert abs(srgb_to_linear(0.5) - 0.21404) < 1e-4
    assert abs(srgb_to_linear(0.04) - 0.04 / 12.92) < 1e-12
    r = srgb_to_linear((0.0, 0.5, 1.0))
    assert isinstance(r, tuple) and len(r) == 3
    print("srgb ok:", r)
    print("all shading tests passed")
