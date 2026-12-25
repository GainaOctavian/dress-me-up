"""Image pipeline for clothing photos:
cut out the item, add an indigo glow on its contour, detect colors (pixels)
and suggest category + tags (FashionSigLIP zero-shot, vision.py). Pure functions, no I/O,
so it can be checked on local files."""
import io
from functools import lru_cache

import numpy as np
from PIL import Image, ImageFilter

from app.backend.common import layering
from app.backend.worker import anchors, vision

MAX_SIDE = 1024
GLOW_RGB = (99, 102, 241)  # app primarySoft (#6366f1)
GLOW_OPACITY = 0.6

# ---------------------------------------------------------------- cutout


@lru_cache(maxsize=1)
def _rembg_session():
    from rembg import new_session  # heavy import, load once
    # u2net leaves far fewer half-transparent "smoky" areas on clothes
    # than isnet-general-use (measured on the seed photos)
    return new_session("u2net")


def _plain_background_mask(rgb: np.ndarray):
    """For product shots on a plain light background: foreground = every
    pixel not connected to the border through near-background color.
    Catches what the model misses (black tee on white). None if the
    background isn't plain (normal phone photos)."""
    from scipy import ndimage
    border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]]).astype(float)
    # median + share, not mean/std: the item often touches the frame
    bg = np.median(border, axis=0)
    on_bg = np.abs(border - bg).max(-1) < 28
    if bg.min() < 215 or on_bg.mean() < 0.6:
        return None
    near_bg = np.abs(rgb.astype(float) - bg).max(-1) < 28
    labels, _ = ndimage.label(near_bg)
    edge_labels = np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
    background = np.isin(labels, edge_labels[edge_labels > 0])
    fg = ndimage.binary_fill_holes(~background)
    fg = ndimage.binary_opening(fg, iterations=2)  # drop specks
    return fg


def _drop_small_parts(alpha: np.ndarray, keep_ratio: float = 0.05) -> np.ndarray:
    """Remove islands smaller than keep_ratio of the biggest one (captions,
    logos, specks), keeping e.g. both shoes of a pair."""
    from scipy import ndimage
    labels, n = ndimage.label(alpha > 128)
    if n <= 1:
        return alpha
    sizes = ndimage.sum(np.ones_like(labels), labels, range(1, n + 1))
    keep = np.isin(labels, 1 + np.flatnonzero(sizes >= keep_ratio * sizes.max()))
    # grow the kept area a little so soft edges around it survive
    keep = ndimage.binary_dilation(keep, iterations=3)
    return alpha * keep


def person_alpha(image: Image.Image) -> np.ndarray:
    """A person's matte on the whole photo (no crop: the body measurement
    checks the edges for a cut-off head or feet), longest side 1600 px."""
    from rembg import remove
    rgb_img = image.convert("RGB")
    rgb_img.thumbnail((1600, 1600))
    return np.asarray(remove(rgb_img, session=_rembg_session()).getchannel("A"))


def cut_out(image: Image.Image) -> Image.Image:
    """RGBA with a transparent background, cropped to the item."""
    from rembg import remove
    rgb_img = image.convert("RGB")
    rgb_img.thumbnail((1600, 1600))
    rgba = remove(rgb_img, session=_rembg_session()).convert("RGBA")
    # harden the matte: faint/half pixels become clean edges, not haze
    alpha = np.asarray(rgba.getchannel("A")).astype(float)
    alpha = np.clip((alpha - 50) * 255 / (200 - 50), 0, 255)
    plain = _plain_background_mask(np.asarray(rgb_img))
    # only when the model clearly missed the item (black tee -> just its
    # print); otherwise the plain mask would add shadows under the item
    if plain is not None and (alpha > 128).sum() < 0.6 * plain.sum():
        alpha = np.maximum(alpha, plain * 255.0)
    alpha = _drop_small_parts(alpha)
    mask = Image.fromarray(alpha.astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.8))
    rgba.putalpha(mask)
    bbox = mask.point(lambda a: 255 if a > 12 else 0).getbbox()
    return rgba.crop(bbox) if bbox else rgba


def add_glow(cutout: Image.Image) -> tuple:
    """Soft indigo glow behind the item's contour (the 'pop'), on a padded
    transparent canvas so the glow isn't clipped. Also returns the plain
    cutout on the same canvas (garments on the mannequin, plan 13), so
    anchors computed on one fit the other."""
    cutout.thumbnail((MAX_SIDE, MAX_SIDE))
    w, h = cutout.size
    pad = max(8, int(max(w, h) * 0.06))
    canvas_size = (w + 2 * pad, h + 2 * pad)

    alpha = Image.new("L", canvas_size, 0)
    alpha.paste(cutout.getchannel("A"), (pad, pad))
    spread = alpha.filter(ImageFilter.MaxFilter(_odd(pad // 3)))
    blurred = spread.filter(ImageFilter.GaussianBlur(pad * 0.45))
    glow_alpha = blurred.point(lambda a: int(a * GLOW_OPACITY))

    glow = Image.new("RGBA", canvas_size, GLOW_RGB + (0,))
    glow.putalpha(glow_alpha)
    plain = Image.new("RGBA", canvas_size, (0, 0, 0, 0))
    plain.alpha_composite(cutout, (pad, pad))
    glow.alpha_composite(cutout, (pad, pad))
    return glow, plain


def _odd(n: int) -> int:
    return max(3, n | 1)


def to_png_bytes(image: Image.Image) -> bytes:
    buf = io.BytesIO()
    image.save(buf, format="PNG", optimize=True)
    return buf.getvalue()

# ---------------------------------------------------------------- colors


# name -> sRGB; names match what users type in the item form
PALETTE = {
    "black": (25, 25, 25), "white": (245, 245, 242), "gray": (128, 128, 128),
    "light gray": (200, 200, 200), "navy": (30, 40, 80), "blue": (45, 95, 200),
    "light blue": (150, 185, 230), "red": (200, 30, 40), "burgundy": (110, 25, 45),
    "pink": (240, 150, 180), "orange": (240, 130, 40), "yellow": (240, 210, 60),
    "beige": (215, 195, 160), "brown": (115, 75, 45), "khaki": (165, 150, 105),
    "green": (45, 140, 65), "olive": (95, 105, 50), "purple": (110, 60, 150),
}


def _to_lab(rgb: np.ndarray) -> np.ndarray:
    """sRGB (0-255, Nx3) -> CIELAB, so 'closest color' matches perception."""
    c = rgb / 255.0
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    xyz = c @ np.array([[0.4124, 0.3576, 0.1805],
                        [0.2126, 0.7152, 0.0722],
                        [0.0193, 0.1192, 0.9505]]).T
    xyz /= np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[:, 1] - 16,
                     500 * (f[:, 0] - f[:, 1]),
                     200 * (f[:, 1] - f[:, 2])], axis=1)


_PALETTE_NAMES = list(PALETTE)
_PALETTE_LAB = _to_lab(np.array([PALETTE[n] for n in _PALETTE_NAMES], dtype=float))


def dominant_colors(cutout: Image.Image, k: int = 4, min_share: float = 0.15) -> list:
    """Named colors covering >= min_share of the item, biggest first."""
    rgba = np.asarray(cutout.convert("RGBA")).reshape(-1, 4)
    pixels = rgba[rgba[:, 3] > 200][:, :3].astype(float)
    if len(pixels) == 0:
        return []
    rng = np.random.default_rng(0)
    if len(pixels) > 6000:
        pixels = pixels[rng.choice(len(pixels), 6000, replace=False)]
    lab = _to_lab(pixels)
    # small k-means in Lab space
    centers = lab[rng.choice(len(lab), min(k, len(lab)), replace=False)]
    for _ in range(12):
        labels = np.argmin(((lab[:, None] - centers[None]) ** 2).sum(-1), axis=1)
        centers = np.array([lab[labels == i].mean(0) if (labels == i).any() else centers[i]
                            for i in range(len(centers))])
    shares = np.bincount(labels, minlength=len(centers)) / len(lab)
    names = []
    for i in np.argsort(-shares):
        if shares[i] < min_share:
            break
        name = _PALETTE_NAMES[int(np.argmin(((_PALETTE_LAB - centers[i]) ** 2).sum(-1)))]
        if name not in names:
            names.append(name)
    return names[:3]

# ---------------------------------------------------------------- type and tags


# garment types come from common/layering.py (plan 11): the best match sets
# subcategory + category, and its label becomes a tag
GARMENTS = {key: sub.prompt for key, sub in layering.SUBCATEGORIES.items()}
# Two steps, because hundreds of close prompts at once would make it miss
# what it gets right: first the family (tee, sweater, boots, ...), then a
# variant of it (turtleneck) only when it is fairly sure; else the plain type.
FAMILIES = {}
for _key in GARMENTS:
    FAMILIES.setdefault(layering.family(_key), []).append(_key)
VARIANT_MIN_PROB = 0.5  # ponytail: a first guess, tune it on real photos like TAG_MIN_PROB


def pick_type(probs_of) -> str:
    """`probs_of(types)` -> their probabilities (one softmax over just those)."""
    def best(types):
        p = [float(x) for x in probs_of(types)]
        i = max(range(len(p)), key=p.__getitem__)
        return types[i], p[i]
    root, _ = best(list(FAMILIES))
    kind, p = best(FAMILIES[root])
    return kind if p >= VARIANT_MIN_PROB else root


# one tag per group, only when the model is fairly sure
TAG_GROUPS = {
    # no "business" (overlaps formal, landed on graphic tees) and no
    # "nylon" (picked for nearly everything)
    "style": ["casual", "formal", "sporty", "streetwear", "outdoor", "vintage"],
    "pattern": ["plain", "striped", "plaid", "graphic print", "logo"],
    "material": ["denim", "leather", "knit", "cotton", "wool", "suede", "canvas"],
    # "all-season" lets it decline instead of forcing summer vs winter
    "season": ["summer", "winter", "all-season"],
}
# tuned on the seed photos: lower values made "nylon"/"business"/"winter"
# show up on almost everything
TAG_MIN_PROB = {"style": 0.5, "pattern": 0.45, "material": 0.55, "season": 0.6}
SKIP_TAGS = {"plain", "all-season"}  # informative for the model, noise as a tag


# the neckline, for the 3D garment (renderer `outfit3d.SEEN_NECK`): tells apart
# what a plain "sweater" or "t-shirt" leaves open
NECKS = {
    "round": "a garment with a round crew neck",
    "v": "a garment with a v-neck",
    "high": "a garment with a turtleneck",
    "collar": "a garment with a shirt collar",
    "hood": "a garment with a hood",
}
NECK_MIN_PROB = 0.6  # on labelled photos: right ones 0.42-1.0, a wrong pick stayed under


@lru_cache(maxsize=1)
def _prompts() -> dict:
    return {
        "garment": vision.embed_texts([f"a product photo of {p}" for p in GARMENTS.values()]),
        "neck": vision.embed_texts(list(NECKS.values())),
        **{group: vision.embed_texts([f"a photo of {t} clothing" for t in tags])
           for group, tags in TAG_GROUPS.items()},
    }


def suggest(cutout: Image.Image) -> dict:
    """{"subcategory", "category", "tags", "neck"} read off the photo."""
    prompts = _prompts()
    # trained on normal photos: show it the item on white
    flat = Image.new("RGB", cutout.size, (255, 255, 255))
    flat.paste(cutout, mask=cutout.getchannel("A"))
    image = vision.embed_image(flat)

    garment_keys = list(GARMENTS)
    garment = pick_type(lambda types: vision.probabilities(
        image, prompts["garment"][[garment_keys.index(t) for t in types]]))
    sub = layering.SUBCATEGORIES[garment]
    # "turtleneck" + "sweater": both are words people filter by
    tags = [layering.SUBCATEGORIES[t].label.lower() for t in layering.lineage(garment)]
    for group, names in TAG_GROUPS.items():
        p = vision.probabilities(image, prompts[group])
        best = int(p.argmax())
        if names[best] == "canvas" and sub.category in ("top", "bottom", "dress"):
            continue  # it calls any plain cotton that, and the 3D material follows the tag
        if float(p[best]) >= TAG_MIN_PROB[group] and names[best] not in SKIP_TAGS:
            tags.append(names[best])
    neck = None
    if sub.slot in (layering.Slot.TORSO, layering.Slot.FULL):
        p = vision.probabilities(image, prompts["neck"])
        if float(p.max()) >= NECK_MIN_PROB:
            neck = list(NECKS)[int(p.argmax())]
    return {"subcategory": garment, "category": sub.category, "tags": tags, "neck": neck}


def process(original: bytes) -> dict:
    """Full pipeline on the uploaded bytes."""
    image = Image.open(io.BytesIO(original))
    image.load()
    cutout = cut_out(image)
    result = suggest(cutout)
    result["colors"] = dominant_colors(cutout)
    final, plain = add_glow(cutout)
    result["png"] = to_png_bytes(final)
    result["plain_png"] = to_png_bytes(plain)
    result["fit"] = anchors.anchors(np.asarray(final.getchannel("A")))
    result["width"], result["height"] = final.size
    return result
