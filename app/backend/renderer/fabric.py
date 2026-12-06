"""What an item's photo says about its fabric, in parts (plan 19, v6).

Splits the item's cutout photo into:
- base colour: robust dominant colour of the cloth (unaffected by large prints
  or lighting gradients across folds);
- pattern (`tile`): an illumination-flattened, period-aligned, seamless repeating
  tile (stripes, plaid, gingham, knit), repeated at its real scale in 360 deg;
- decals (`decals`): localized prints, logos, pockets, badges kept as crisp
  cut-outs with soft unmixed alpha (no sticker halo) and gentle exposure
  harmonisation — works on BOTH plain garments (including huge >40% prints and
  achromatic text) AND patterned garments (e.g. chest logo on a plaid shirt).

Photo and garment are aligned via `photo_coords` (refined neckline dip,
clamped shoulder width on tops, and per-leg crotch-to-hem alignment on legs).
"""
from dataclasses import dataclass
from typing import Optional, Sequence, Tuple

import numpy as np

try:
    from scipy import ndimage as _ndimage
except Exception:  # pragma: no cover - fallback when host lacks scipy
    _ndimage = None

PLAIN = 0.60            # share of cloth close to base colour -> plain cloth
NEAR, FAR = 11.0, 20.0  # Lab distances on illumination-flattened cloth
MIN_DECAL = 0.0004      # of cloth area (catches small chest logos too)


@dataclass
class Fabric:
    colour: tuple                         # sRGB 0..1
    tile: Optional[np.ndarray] = None     # RGB uint8, repeats every tile.shape[:2] photo px
    decals: Optional[np.ndarray] = None   # RGBA uint8, photo-sized, transparent except prints


# ------------------------------------------------------------------ colour & filters

def _lab(rgb: np.ndarray) -> np.ndarray:
    c = np.clip(rgb, 0.0, 255.0) / 255.0
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    xyz = c @ np.array([[0.4124564, 0.2126729, 0.0193339],
                        [0.3575761, 0.7151522, 0.1191920],
                        [0.1804375, 0.0721750, 0.9503041]])
    xyz /= np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(np.maximum(xyz, 0.0)), 7.787 * xyz + 16.0 / 116.0)
    return np.stack([116.0 * f[..., 1] - 16.0,
                     500.0 * (f[..., 0] - f[..., 1]),
                     200.0 * (f[..., 1] - f[..., 2])], axis=-1)


def _lab_to_rgb(lab: np.ndarray) -> np.ndarray:
    fy = (lab[..., 0] + 16.0) / 116.0
    fx = fy + lab[..., 1] / 500.0
    fz = fy - lab[..., 2] / 200.0
    f = np.stack([fx, fy, fz], axis=-1)
    xyz = np.where(f > 0.206893034, f ** 3, (f - 16.0 / 116.0) / 7.787)
    xyz *= np.array([0.95047, 1.0, 1.08883])
    lin = xyz @ np.array([[3.2404542, -0.9692660, 0.0556434],
                          [-1.5371385, 1.8760108, -0.2040259],
                          [-0.4985314, 0.0415560, 1.0572252]])
    lin = np.clip(lin, 0.0, 1.0)
    srgb = np.where(lin > 0.0031308, 1.055 * (lin ** (1.0 / 2.4)) - 0.055, 12.92 * lin)
    return np.clip(srgb * 255.0, 0.0, 255.0)


def _gauss(arr: np.ndarray, sigma: float) -> np.ndarray:
    if sigma <= 0.1:
        return arr.astype(float, copy=True)
    if _ndimage is not None:
        return _ndimage.gaussian_filter(arr.astype(float), sigma, mode="constant", cval=0.0, truncate=3.0)
    r = max(1, int(3.0 * sigma + 0.5))
    x = np.arange(-r, r + 1, dtype=float)
    k = np.exp(-0.5 * (x / sigma) ** 2)
    k /= k.sum()
    out = arr.astype(float)
    for axis in (0, 1):
        n = out.shape[axis]
        nfft = 1 << int(np.ceil(np.log2(max(n + 2 * r, 2))))
        spec = np.fft.rfft(out, nfft, axis=axis)
        kf = np.fft.rfft(k, nfft)
        kf = kf[:, None] if axis == 0 else kf[None, :]
        full = np.fft.irfft(spec * kf, nfft, axis=axis)
        out = np.take(full, np.arange(r, r + n), axis=axis)
    return out


def _grad_mag(img: np.ndarray, sigma: float = 1.0) -> np.ndarray:
    if _ndimage is not None:
        return _ndimage.gaussian_gradient_magnitude(img.astype(float), sigma)
    sm = _gauss(img, sigma)
    gy, gx = np.gradient(sm)
    return np.hypot(gx, gy)


def _erode(mask: np.ndarray, iterations: int = 1) -> np.ndarray:
    if _ndimage is not None:
        return _ndimage.binary_erosion(mask, iterations=iterations)
    m = mask.astype(bool).copy()
    for _ in range(iterations):
        p = np.pad(m, 1, constant_values=False)
        m = p[1:-1, 1:-1] & p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:]
    return m


def _dilate(mask: np.ndarray, iterations: int = 1) -> np.ndarray:
    if _ndimage is not None:
        return _ndimage.binary_dilation(mask, iterations=iterations)
    m = mask.astype(bool).copy()
    for _ in range(iterations):
        p = np.pad(m, 1, constant_values=False)
        m = p[1:-1, 1:-1] | p[:-2, 1:-1] | p[2:, 1:-1] | p[1:-1, :-2] | p[1:-1, 2:]
    return m


def _edt(mask: np.ndarray) -> np.ndarray:
    if _ndimage is not None:
        return _ndimage.distance_transform_edt(mask)
    # fast multi-pass chamfer fallback when scipy isn't installed
    h, w = mask.shape
    dist = np.where(mask, 1e6, 0.0)
    for y in range(h):
        for x in range(w):
            if dist[y, x] > 0:
                best = dist[y, x]
                if y > 0:
                    best = min(best, dist[y - 1, x] + 1.0)
                if x > 0:
                    best = min(best, dist[y, x - 1] + 1.0)
                dist[y, x] = best
    for y in range(h - 1, -1, -1):
        for x in range(w - 1, -1, -1):
            if dist[y, x] > 0:
                best = dist[y, x]
                if y + 1 < h:
                    best = min(best, dist[y + 1, x] + 1.0)
                if x + 1 < w:
                    best = min(best, dist[y, x + 1] + 1.0)
                dist[y, x] = best
    return dist


def _label(mask: np.ndarray) -> Tuple[np.ndarray, int]:
    if _ndimage is not None:
        return _ndimage.label(mask)
    # 4-connected BFS fallback
    h, w = mask.shape
    lab = np.zeros((h, w), dtype=np.int32)
    cur = 0
    ys, xs = np.nonzero(mask)
    for sy, sx in zip(ys.tolist(), xs.tolist()):
        if lab[sy, sx] != 0:
            continue
        cur += 1
        stack = [(sy, sx)]
        lab[sy, sx] = cur
        while stack:
            cy, cx = stack.pop()
            for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and lab[ny, nx] == 0:
                    lab[ny, nx] = cur
                    stack.append((ny, nx))
    return lab, cur


def _min_filter_square(mask: np.ndarray, n: int) -> np.ndarray:
    """True at (cy, cx) when the n x n square [cy-n//2 : cy-n//2+n, ...] lies inside `mask`."""
    if _ndimage is not None:
        return _ndimage.minimum_filter(mask, size=n, mode="constant", cval=False)
    ii = np.pad(mask.astype(np.int32), ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    h, w = mask.shape
    out = np.zeros((h, w), dtype=bool)
    if n > h or n > w:
        return out
    sums = ii[n:, n:] - ii[:-n, n:] - ii[n:, :-n] + ii[:-n, :-n]
    r0 = n // 2
    out[r0:r0 + sums.shape[0], r0:r0 + sums.shape[1]] = sums == n * n
    return out


# ------------------------------------------------------------------ analysis

def _local_field(channel: np.ndarray, cloth: np.ndarray, sigma: float) -> np.ndarray:
    """Normalised Gaussian convolution inside `cloth` (no edge bleed)."""
    w = cloth.astype(float)
    num = _gauss(channel * w, sigma)
    den = _gauss(w, sigma)
    return num / np.maximum(den, 1e-6)


def _robust_base_lab(lab_flat: np.ndarray, cloth: np.ndarray, edt: np.ndarray) -> np.ndarray:
    """Dominant cloth colour in Lab. Biased toward the outer garment ring
    (away from the chest centre where huge graphic prints sit) and refined by
    mode-seeking in Lab so even a >45% print doesn't pull the base colour."""
    vals = lab_flat[cloth]
    if len(vals) == 0:
        return np.array([50.0, 0.0, 0.0])
    d_max = float(edt[cloth].max())
    # outer interior band (15%..55% of distance from silhouette edge): sleeves,
    # shoulders, hem, sides — almost always plain cloth even with huge chest prints
    ring = cloth & (edt >= max(3.0, 0.12 * d_max)) & (edt <= max(8.0, 0.55 * d_max))
    sample = lab_flat[ring] if ring.sum() >= 200 else vals
    if len(sample) > 8000:
        step = len(sample) // 8000
        sample = sample[::step]
    # quantised 3D Lab histogram mode (bin width 6 Lab units)
    q = np.floor(sample / 6.0).astype(np.int32)
    uniq, counts = np.unique(q, axis=0, return_counts=True)
    peak_bin = uniq[int(np.argmax(counts))]
    seed = (peak_bin + 0.5) * 6.0
    # mean-shift / median refinement around the mode on ALL cloth pixels
    for radius in (18.0, 12.0):
        dist = np.linalg.norm((vals - seed) * np.array([0.7, 1.0, 1.0]), axis=1)
        near = dist < radius
        if near.sum() >= max(20, int(0.05 * len(vals))):
            seed = np.median(vals[near], axis=0)
    return seed


def _inscribed_patches(cloth: np.ndarray, edt: np.ndarray, max_patches: int = 3):
    """Up to `max_patches` non-overlapping cloth-only square slices (largest first)."""
    h, w = cloth.shape
    ys, xs = np.nonzero(cloth)
    if len(ys) == 0:
        return []
    cloth_w = int(xs.max() - xs.min() + 1)
    # try largest square that fits inside `cloth`
    work = edt.copy()
    patches = []
    min_side = max(24, int(0.14 * cloth_w))
    max_side = max(min_side, int(0.45 * cloth_w))
    for _ in range(max_patches):
        idx = int(np.argmax(work))
        cy, cx = divmod(idx, w)
        r = int(work[cy, cx] / np.sqrt(2.0))
        side = min(max_side, 2 * r)
        if side < min_side:
            break
        half = side // 2
        y0, x0 = max(0, cy - half), max(0, cx - half)
        y1, x1 = min(h, y0 + side), min(w, x0 + side)
        if (y1 - y0) >= min_side and (x1 - x0) >= min_side and cloth[y0:y1, x0:x1].all():
            patches.append((y0, y1, x0, x1))
        work[max(0, y0 - half):min(h, y1 + half), max(0, x0 - half):min(w, x1 + half)] = 0.0
    return patches


def _detect_period(lab_flat: np.ndarray, cloth: np.ndarray, edt: np.ndarray
                   ) -> Tuple[Optional[int], Optional[int], float]:
    """Detect repeating pattern period (px, py) in pixels and periodicity
    strength (0..1) via normalised 2D FFT autocorrelation on inscribed patches."""
    ys, xs = np.nonzero(cloth)
    if len(ys) < 400:
        return None, None, 0.0
    cloth_w = int(xs.max() - xs.min() + 1)
    lo_p = 6
    hi_p = max(24, int(0.28 * cloth_w))
    patches = _inscribed_patches(cloth, edt, max_patches=3)
    if not patches:
        return None, None, 0.0

    best_score = 0.0
    best_px: Optional[int] = None
    best_py: Optional[int] = None

    for y0, y1, x0, x1 in patches:
        patch = lab_flat[y0:y1, x0:x1]
        ph, pw = patch.shape[:2]
        # require meaningful colour/lightness variation (not a flat patch)
        sig = (patch - patch.mean(axis=(0, 1), keepdims=True)) * np.array([0.8, 1.0, 1.0])
        energy = float((sig ** 2).mean())
        if energy < 25.0:  # < ~5 Lab std -> essentially plain
            continue
        # 2D autocorrelation summed across Lab channels (zero-padded to avoid wrap)
        nh = 1 << int(np.ceil(np.log2(2 * ph)))
        nw = 1 << int(np.ceil(np.log2(2 * pw)))
        ac = np.zeros((nh, nw), dtype=float)
        for ch in range(3):
            f = np.fft.rfft2(sig[..., ch], s=(nh, nw))
            ac += np.fft.irfft2(f * np.conj(f), s=(nh, nw))
        # normalise by overlap count so larger lags aren't biased downward
        ones = np.ones((ph, pw), dtype=float)
        fo = np.fft.rfft2(ones, s=(nh, nw))
        cnt = np.fft.irfft2(fo * np.conj(fo), s=(nh, nw))
        zero_val = ac[0, 0] / max(cnt[0, 0], 1.0)
        if zero_val < 1e-6:
            continue
        # 1D horizontal (dy=0, dx in [lo_p..hi_p]) and vertical (dx=0, dy in [lo_p..hi_p])
        max_dx = min(hi_p, pw // 2)
        max_dy = min(hi_p, ph // 2)

        def find_peak(curve: np.ndarray, lo: int):
            if len(curve) <= lo + 2:
                return None, 0.0
            # must dip first (below 0.5) before rising to a genuine repeat peak
            seg = curve[1:]
            dips = np.flatnonzero(seg < 0.45)
            start = max(lo, int(dips[0]) + 2) if len(dips) else lo
            if start >= len(curve) - 1:
                return None, 0.0
            sub = curve[start:]
            # local maxima
            peaks = [i for i in range(1, len(sub) - 1) if sub[i] >= sub[i - 1] and sub[i] >= sub[i + 1]]
            if not peaks:
                idx = int(np.argmax(sub))
            else:
                # choose first strong positive peak (> 75% of max peak) = fundamental period
                mx = max(sub[i] for i in peaks)
                if mx <= 0.0:
                    return None, 0.0
                idx = next(i for i in peaks if sub[i] >= 0.75 * mx)
            val = float(sub[idx])
            return (start + idx if val > 0.30 else None), max(0.0, val)

        hx = ac[0, :max_dx + 1] / np.maximum(cnt[0, :max_dx + 1], 1.0) / zero_val
        vy = ac[:max_dy + 1, 0] / np.maximum(cnt[:max_dy + 1, 0], 1.0) / zero_val
        px, sx = find_peak(hx, lo_p)
        py, sy = find_peak(vy, lo_p)
        score = max(sx, sy)
        if score > best_score:
            best_score, best_px, best_py = score, px, py
    return best_px, best_py, best_score


def analyse(image: np.ndarray, tags: Sequence[str] = ()) -> Fabric:
    """`image`: the item's RGBA cutout; `tags`: optional CLIP tags."""
    alpha_mask = image[..., 3] > 128
    cloth = _erode(alpha_mask, iterations=4)
    if cloth.sum() < 100:
        cloth = alpha_mask
    if cloth.sum() < 16:
        rgb = image[..., :3][alpha_mask] if alpha_mask.any() else image[..., :3].reshape(-1, 3)
        return Fabric(tuple(np.median(rgb, axis=0) / 255.0))

    ys, xs = np.nonzero(cloth)
    cloth_w = max(1, int(xs.max() - xs.min() + 1))
    edt = _edt(alpha_mask)

    lab = _lab(image[..., :3].astype(float))
    # Two-pass illumination field inside cloth: estimate coarse base first so
    # large solid prints don't drag down `l_bg` and fade their own centres!
    coarse_base = _robust_base_lab(lab, cloth, edt)
    d_coarse = np.sqrt((((lab - coarse_base) * np.array([0.5, 1.0, 1.0])) ** 2).sum(-1))
    bg_support = cloth & (d_coarse < 20.0)
    if bg_support.sum() < max(100, int(0.25 * cloth.sum())):
        bg_support = cloth  # all-over pattern: flatten across whole cloth
    sigma_bg = max(20.0, 0.15 * cloth_w)
    l_bg = _local_field(lab[..., 0], bg_support, sigma_bg)
    med_l = float(np.median(lab[..., 0][bg_support]))
    l_flat = np.clip(lab[..., 0] - l_bg + med_l, 0.0, 100.0)
    lab_flat = np.stack([l_flat, lab[..., 1], lab[..., 2]], axis=-1)
    rgb_flat = _lab_to_rgb(lab_flat)

    base = _robust_base_lab(lab_flat, cloth, edt)
    d = np.sqrt((((lab_flat - base) * np.array([0.65, 1.0, 1.0])) ** 2).sum(-1))
    near = cloth & (d < NEAR)
    # base sRGB from illumination-flattened cloth near base colour
    colour = tuple(float(v) for v in np.median(rgb_flat[near if near.any() else cloth], axis=0) / 255.0)

    plain_share = float((d[cloth] < NEAR).mean())
    px, py, period_score = _detect_period(lab_flat, cloth, edt)

    tag_set = {t.lower() for t in (tags or ())}
    tag_pattern = bool(tag_set & {"striped", "plaid", "checkered", "gingham", "polka dot"})
    tag_graphic = bool(tag_set & {"graphic print", "logo"})

    # Decide if the fabric has a repeating pattern vs plain (+ optional decals):
    # - Genuine periodicity (stripes, plaid, checks) -> tile
    # - High dispersion spread uniformly across BOTH border ring and interior -> tile
    # - A huge graphic print covering >40% of the centre has plain border ring & low periodicity -> NOT tile!
    d_max = float(edt[cloth].max())
    # outer border-interior ring (sides, sleeves, hem — plain even under huge chest prints)
    ring = cloth & (edt >= max(3.0, 0.06 * d_max)) & (edt <= max(10.0, 0.28 * d_max))
    ring_plain = float((d[ring] < NEAR).mean()) if ring.sum() >= 100 else plain_share

    has_tile = False
    # A real repeating pattern covers the cloth broadly (including the outer ring),
    # not just a single chest logo/frame sitting on >75% plain cloth!
    pattern_widespread = (plain_share < 0.78 and ring_plain < 0.78) or (tag_pattern and plain_share < 0.90)
    if period_score >= 0.38 and pattern_widespread:
        has_tile = True
    elif tag_pattern and (period_score >= 0.22 or plain_share < 0.78):
        has_tile = True
    elif plain_share < PLAIN and ring_plain < 0.65 and not tag_graphic:
        # widespread non-plain colour even in the outer ring (e.g. non-periodic camo/floral/heather)
        has_tile = True

    tile = None
    decals = None
    if has_tile:
        tile = _tile(rgb_flat, cloth, lab_flat, px, py)
        # still check for localized contrasting logos/badges/pockets over the pattern!
        decals = _decals_on_pattern(image, cloth, lab_flat, l_bg, med_l, edt, tile)
    else:
        decals = _decals(image, cloth, lab, lab_flat, l_bg, med_l, base, edt)

    return Fabric(colour=colour, tile=tile, decals=decals)


# ------------------------------------------------------------------ decals

def _extract_decal_rgba(image: np.ndarray, keep: np.ndarray, cloth: np.ndarray,
                        bg_dist: np.ndarray, l_bg: np.ndarray, base_l: float,
                        soft_lo: float, soft_hi: float) -> Optional[np.ndarray]:
    """Turn kept decal components into an RGBA image with soft unmixed alpha
    (background cloth between letters fades cleanly to alpha=0, no sticker halo)
    and gentle exposure harmonisation against `base_l`."""
    if not keep.any():
        return None
    # tight 2-px dilation captures anti-aliased fringe without swallowing wide background
    region = _dilate(keep, iterations=2) & cloth
    # colour-unmixed alpha: pixels close to local background fade smoothly to 0
    unmix = np.clip((bg_dist - soft_lo) / max(soft_hi - soft_lo, 1e-6), 0.0, 1.0)
    # keep interior of solid shapes opaque while feathering background gaps
    alpha = np.where(region, unmix, 0.0)
    alpha = _gauss(alpha, 0.6)
    alpha = np.clip(alpha * 1.25, 0.0, 1.0) * region
    if (alpha > 0.1).sum() < 12:
        return None
    # gentle exposure harmonisation so decal lighting matches base_l
    out_rgb = image[..., :3].astype(float)
    dl = np.clip(base_l - l_bg, -12.0, 12.0) * 0.5
    if np.abs(dl[region]).mean() > 0.5:
        lab_patch = _lab(out_rgb)
        lab_patch[..., 0] = np.clip(lab_patch[..., 0] + dl, 0.0, 100.0)
        out_rgb = _lab_to_rgb(lab_patch)
    out = np.zeros_like(image)
    out[..., :3] = np.clip(np.round(out_rgb), 0, 255).astype(np.uint8)
    out[..., 3] = np.clip(np.round(alpha * 255.0), 0, 255).astype(np.uint8)
    return out


def _decals(image: np.ndarray, cloth: np.ndarray, lab: np.ndarray, lab_flat: np.ndarray,
            l_bg: np.ndarray, med_l: float, base: np.ndarray, edt: np.ndarray) -> Optional[np.ndarray]:
    """Extract prints, logos, text and pockets on a plain garment."""
    h, w = cloth.shape
    cloth_area = int(cloth.sum())
    # local background Lab for crisp fold rejection & subtle print detection
    sigma_loc = max(14.0, 0.07 * min(h, w))
    loc_a = _local_field(lab[..., 1], cloth, sigma_loc)
    loc_b = _local_field(lab[..., 2], cloth, sigma_loc)
    grad_l = _grad_mag(lab_flat[..., 0], 0.9)
    grad_c = np.hypot(_grad_mag(lab[..., 1], 0.9), _grad_mag(lab[..., 2], 0.9))
    grad = np.maximum(grad_l, grad_c)

    # Deviation from global flattened base: chroma full weight; lightness weighted
    # higher where edges are crisp (keeps dark-gray-on-white / black-on-gray text!)
    dl_abs = np.abs(lab_flat[..., 0] - base[0])
    dc = np.hypot(lab_flat[..., 1] - base[1], lab_flat[..., 2] - base[2])
    # crisp-edge boost for achromatic prints
    sharp_boost = np.clip(grad_l / 4.0, 0.55, 1.0)
    d_global = np.hypot(dl_abs * sharp_boost, dc)
    # local contrast catches subtle prints even under uneven lighting
    d_local = np.sqrt(((lab[..., 0] - l_bg) * 0.85) ** 2 + (lab[..., 1] - loc_a) ** 2 + (lab[..., 2] - loc_b) ** 2)

    off = cloth & ((d_global > FAR) | ((d_local > 16.0) & (grad > 3.0) & (d_global > 11.0)))
    if not off.any():
        return None
    # connect 1-px antialiasing gaps WITHOUT aggressive opening/closing
    labels, n = _label(off)
    if not n:
        return None

    margin = max(4, int(0.02 * min(h, w)))
    edge_band = edt < margin
    min_px = max(16, int(MIN_DECAL * cloth_area))
    keep = np.zeros_like(off)

    for i in range(1, n + 1):
        c = labels == i
        area = int(c.sum())
        if area < min_px:
            continue
        # Reject rim/silhouette artifacts (collar trim, hood fur, cutout halo):
        # if a large fraction of the component sits inside the thin outer rim, drop it.
        # Large interior prints that merely graze the hem/collar stay.
        edge_frac = float((c & edge_band).sum()) / area
        if edge_frac > 0.35 or ((c & edge_band).any() and area < 0.02 * cloth_area):
            continue
        dl_med = float(np.median(lab_flat[c][:, 0]) - base[0])
        dc_med = float(np.linalg.norm(np.median(lab_flat[c][:, 1:], axis=0) - base[1:]))
        # rim sharpness: prints have crisp edges, fabric folds have soft gradients
        rim = (c & ~_erode(c, iterations=2)) | (_dilate(c, iterations=1) & ~c & cloth)
        rim_grad = float(grad[rim].mean()) if rim.any() else 0.0
        sharp = rim_grad / max(1.0, abs(dl_med))
        # reject soft shadows / folds (low rim gradient & low chroma)
        if sharp < 0.11 and dc_med < 14.0:
            continue
        if dl_med < 0 and dc_med < 10.0 and sharp < 0.18:
            continue
        keep |= c

    if not keep.any():
        return None
    # soft unmixing uses full lightness+chroma distance from base so letters stay crisp
    d_unmix = np.hypot(dl_abs * 0.85, dc)
    return _extract_decal_rgba(image, keep, cloth, d_unmix, l_bg, float(base[0]), soft_lo=7.0, soft_hi=17.0)


def _decals_on_pattern(image: np.ndarray, cloth: np.ndarray, lab_flat: np.ndarray,
                       l_bg: np.ndarray, med_l: float, edt: np.ndarray,
                       tile: np.ndarray) -> Optional[np.ndarray]:
    """Detect localized contrasting decals (e.g. embroidered chest logo, badge,
    patch) on top of a patterned garment without picking up the pattern itself."""
    h, w = cloth.shape
    cloth_area = int(cloth.sum())
    tlab = _lab(tile.astype(float)).reshape(-1, 3)
    # represent the pattern's colour palette by up to 6 quantised clusters
    q = np.floor(tlab / 8.0).astype(np.int32)
    uniq, counts = np.unique(q, axis=0, return_counts=True)
    top = uniq[np.argsort(-counts)[:6]]
    palette = []
    for b in top:
        sel = (q == b).all(axis=1)
        if sel.sum() >= max(4, int(0.02 * len(tlab))):
            palette.append(np.median(tlab[sel], axis=0))
    if not palette:
        return None
    pal = np.asarray(palette)  # (K, 3)
    # min Lab distance of every cloth pixel to the pattern's colour palette
    flat_c = lab_flat[cloth]
    dists = np.min(np.linalg.norm((flat_c[:, None, :] - pal[None, :, :]) * np.array([0.75, 1.0, 1.0]), axis=-1), axis=1)
    d_map = np.zeros((h, w), dtype=float)
    d_map[cloth] = dists

    off = cloth & (d_map > 24.0)
    if not off.any():
        return None
    labels, n = _label(off)
    margin = max(6, int(0.03 * min(h, w)))
    edge_band = edt < margin
    min_px = max(20, int(MIN_DECAL * cloth_area))
    max_px = int(0.18 * cloth_area)  # localized logo/patch, not half the shirt
    keep = np.zeros_like(off)
    for i in range(1, n + 1):
        c = labels == i
        area = int(c.sum())
        if area < min_px or area > max_px or (c & edge_band).any():
            continue
        # compact patch check (ignore thin random stripe-boundary slivers)
        cy, cx = np.nonzero(c)
        bbox_area = max(1, (cy.max() - cy.min() + 1) * (cx.max() - cx.min() + 1))
        if area / bbox_area < 0.22:
            continue
        keep |= c
    if not keep.any():
        return None
    return _extract_decal_rgba(image, keep, cloth, d_map, l_bg, med_l, soft_lo=12.0, soft_hi=24.0)


# ------------------------------------------------------------------ seamless tile

def _make_seamless(src: np.ndarray, y0: int, x0: int, th: int, tw: int,
                   period_x: Optional[int], period_y: Optional[int]) -> np.ndarray:
    """Create a seamless (th, tw, 3) tile WITHOUT mirror reversal.
    Uses half-shift wrap + cosine cross-blend with extra context when available
    (very narrow band when snapped to a detected period so stripes stay crisp)."""
    h, w = src.shape[:2]
    # narrow feather when snapped to true period, moderate otherwise
    bx = max(2, int(tw * (0.10 if period_x else 0.22)))
    by = max(2, int(th * (0.10 if period_y else 0.22)))

    tile = src[y0:y0 + th, x0:x0 + tw].astype(float).copy()
    # blend each axis by rolling half a tile so the seam sits in the centre,
    # then cross-fading with an overlapping strip from the source (or shifted edge)
    # without mirroring (`[::-1]` caused double-stripe ghosting).
    # Horizontal seam:
    if x0 + tw + bx <= w:
        extra_x = src[y0:y0 + th, x0 + tw:x0 + tw + bx].astype(float)
        wx = 0.5 * (1.0 - np.cos(np.pi * np.linspace(0.0, 1.0, bx)))[None, :, None]
        tile[:, :bx] = extra_x * (1.0 - wx) + tile[:, :bx] * wx
    else:
        rolled = np.roll(tile, tw // 2, axis=1)
        mid = tw // 2
        half = min(bx, mid - 1)
        if half >= 2:
            wx = 0.5 * (1.0 - np.cos(np.pi * np.linspace(0.0, 1.0, 2 * half)))[None, :, None]
            left = tile[:, tw - half:]
            right = tile[:, :half]
            seam = np.concatenate([left, right], axis=1)
            rolled[:, mid - half:mid + half] = rolled[:, mid - half:mid + half] * (1.0 - wx) + seam * wx
            tile = np.roll(rolled, -(tw // 2), axis=1)

    # Vertical seam:
    if y0 + th + by <= h:
        extra_y = src[y0 + th:y0 + th + by, x0:x0 + tw].astype(float)
        # apply same horizontal blend to extra_y if horizontal extra was blended
        if x0 + tw + bx <= w:
            ex_xy = src[y0 + th:y0 + th + by, x0 + tw:x0 + tw + bx].astype(float)
            wx = 0.5 * (1.0 - np.cos(np.pi * np.linspace(0.0, 1.0, bx)))[None, :, None]
            extra_y[:, :bx] = ex_xy * (1.0 - wx) + extra_y[:, :bx] * wx
        wy = 0.5 * (1.0 - np.cos(np.pi * np.linspace(0.0, 1.0, by)))[:, None, None]
        tile[:by, :] = extra_y * (1.0 - wy) + tile[:by, :] * wy
    else:
        rolled = np.roll(tile, th // 2, axis=0)
        mid = th // 2
        half = min(by, mid - 1)
        if half >= 2:
            wy = 0.5 * (1.0 - np.cos(np.pi * np.linspace(0.0, 1.0, 2 * half)))[:, None, None]
            seam = np.concatenate([tile[th - half:, :], tile[:half, :]], axis=0)
            rolled[mid - half:mid + half, :] = rolled[mid - half:mid + half, :] * (1.0 - wy) + seam * wy
            tile = np.roll(rolled, -(th // 2), axis=0)

    return np.clip(np.round(tile), 0, 255).astype(np.uint8)


def _tile(rgb_flat: np.ndarray, cloth: np.ndarray, lab_flat: np.ndarray,
          period_x: Optional[int] = None, period_y: Optional[int] = None) -> np.ndarray:
    """Illumination-flattened, period-aligned, seamless cloth tile."""
    ys, xs = np.nonzero(cloth)
    cloth_w = max(1, int(xs.max() - xs.min() + 1))
    cloth_h = max(1, int(ys.max() - ys.min() + 1))
    base_n = max(24, int(0.14 * cloth_w))
    max_n = max(64, int(0.28 * cloth_w))

    def snap(p: Optional[int], limit: int) -> int:
        if p is None or p < 4:
            return min(base_n, limit)
        # integer multiple of detected period near base_n (at least 24 px)
        k = max(1, int(round(max(24, base_n) / p)))
        sz = k * p
        while sz > limit and k > 1:
            k -= 1
            sz = k * p
        return max(16, min(sz, limit))

    tw = snap(period_x, min(max_n, cloth_w // 2))
    th = snap(period_y, min(max_n, cloth_h // 2))
    if period_x and not period_y:
        th = min(max(tw, base_n), max_n, cloth_h // 2)
    elif period_y and not period_x:
        tw = min(max(th, base_n), max_n, cloth_w // 2)
    tw = max(16, tw)
    th = max(16, th)

    lum = lab_flat[..., 0]
    lo, hi = np.percentile(lum[cloth], [3, 97])
    odd = (lum < lo) | (lum > hi)
    grad = _grad_mag(lum, 1.0)
    g_med = float(np.median(grad[cloth]))
    g_hi = float(np.percentile(grad[cloth], 95))
    mean_lab = lab_flat[cloth].mean(axis=0)
    std_lab = lab_flat[cloth].std(axis=0)

    # find clean cloth-only candidate windows (leaving room for seamless extra pad if possible)
    pad_x = max(2, int(tw * (0.10 if period_x else 0.22)))
    pad_y = max(2, int(th * (0.10 if period_y else 0.22)))
    req_w = tw + pad_x
    req_h = th + pad_y
    n_sq = max(req_w, req_h)
    inside = _min_filter_square(cloth, n_sq)
    if not inside.any():
        inside = _min_filter_square(cloth, max(tw, th))

    best_score = None
    best_pos = None
    step_y = max(4, th // 4)
    step_x = max(4, tw // 4)
    h, w = cloth.shape
    for cy in range(th // 2, h - th // 2, step_y):
        for cx in range(tw // 2, w - tw // 2, step_x):
            if not inside[cy, cx]:
                continue
            y0, x0 = cy - th // 2, cx - tw // 2
            if y0 < 0 or x0 < 0 or y0 + th > h or x0 + tw > w:
                continue
            if not cloth[y0:y0 + th, x0:x0 + tw].all():
                continue
            sl = np.s_[y0:y0 + th, x0:x0 + tw]
            # penalise extreme shadows/highlights, mean colour drift, std mismatch (logos/buttons),
            # and edge-spike anomalies
            mean_diff = float(np.linalg.norm(lab_flat[sl].mean(axis=(0, 1)) - mean_lab))
            std_diff = float(np.linalg.norm(lab_flat[sl].std(axis=(0, 1)) - std_lab))
            spike = float((grad[sl] > max(g_hi, g_med * 3.0 + 5.0)).mean())
            score = float(odd[sl].mean()) * 100.0 + mean_diff + 0.8 * std_diff + spike * 80.0
            if best_score is None or score < best_score:
                best_score = score
                best_pos = (y0, x0)

    if best_pos is None:
        y0 = max(0, min(int(ys.min()), h - th))
        x0 = max(0, min(int(xs.min()), w - tw))
    else:
        y0, x0 = best_pos
    return _make_seamless(rgb_flat, y0, x0, th, tw, period_x, period_y)


# ------------------------------------------------------------------ alignment

def _refine_photo_anchors(p: dict, photo_alpha: Optional[np.ndarray], kind: str) -> dict:
    """Refine neckline dip (collar) on tops and detect crotch on legs directly
    from the cutout alpha mask, without breaking 2D fit.ts anchors."""
    if photo_alpha is None:
        return p
    m = photo_alpha > 200
    ys, xs = np.nonzero(m)
    if len(ys) < 100:
        return p
    out = dict(p)
    y0, y1, x0, x1 = int(ys.min()), int(ys.max()), int(xs.min()), int(xs.max())
    gh, gw = max(1, y1 - y0 + 1), max(1, x1 - x0 + 1)
    c = float(out["collar"][0]) if "collar" in out else float(xs.mean())

    if kind != "legs":
        # neckline dip: top pixel on the narrow central column around `c`
        band = np.abs(xs - c) <= max(2.0, 0.04 * gw)
        if band.any():
            dip_y = float(ys[band].min())
            # use refined dip if within the top 25% of the garment (skips shoulder straps / V-neck high sides)
            if y0 <= dip_y <= y0 + 0.25 * gh:
                out["collar"] = np.array([c, dip_y], dtype=float)
    else:
        # crotch: highest background gap between the two legs in 20%..65% of height
        if "crotch" not in out:
            col = int(round(c))
            col = max(0, min(m.shape[1] - 1, col))
            lo_y = y0 + int(0.15 * gh)
            hi_y = y0 + int(0.75 * gh)
            gaps = np.flatnonzero(~m[lo_y:hi_y, col])
            if len(gaps):
                crotch_y = float(lo_y + gaps[0])
                # verify both legs exist below crotch_y
                below = m[int(crotch_y) + 2:y1, :]
                if below.size and below[:, :col].any() and below[:, col + 1:].any():
                    out["crotch"] = np.array([c, crotch_y], dtype=float)
    return out


def photo_coords(px: np.ndarray, garment: dict, photo_fit: Optional[dict], photo_shape,
                 kind: str = "top", photo_alpha: Optional[np.ndarray] = None) -> Optional[np.ndarray]:
    """Photo pixel under each garment vertex (`px`: its front projection,
    `garment`: mhclo.landmarks of it).
    - Tops: anchored at refined collar, vertical scale from collar->hem, plus
      gently clamped horizontal scale from shoulder_l/r when available.
    - Legs: blends waistband alignment (collar/top -> crotch) with per-leg
      centerline alignment (crotch -> hem_l/r) when crotch is available."""
    if not photo_fit:
        return None
    ph, pw = photo_shape[:2]
    p = {k: np.asarray(v, dtype=float) * np.array([pw, ph], dtype=float)
         for k, v in photo_fit.items() if isinstance(v, (list, tuple)) and len(v) == 2}
    p = _refine_photo_anchors(p, photo_alpha, kind)

    need = ("collar", "hem_l", "hem_r")
    if not all(n in p and n in garment for n in need):
        return None
    length = lambda m: 0.5 * (m["hem_l"][1] + m["hem_r"][1]) - m["collar"][1]
    sy = length(p) / max(1.0, length(garment))
    if sy <= 0:
        return None

    g_col = np.asarray(garment["collar"], dtype=float)
    p_col = np.asarray(p["collar"], dtype=float)

    if kind == "legs" and "crotch" in p and "crotch" in garment:
        g_cr = np.asarray(garment["crotch"], dtype=float)
        p_cr = np.asarray(p["crotch"], dtype=float)
        # waist width scale (clamped)
        sx = sy
        if "top_l" in p and "top_r" in p and "top_l" in garment and "top_r" in garment:
            gw_top = abs(garment["top_l"][0] - garment["top_r"][0])
            pw_top = abs(p["top_l"][0] - p["top_r"][0])
            if gw_top > 5.0 and pw_top > 5.0:
                sx = float(np.clip(pw_top / gw_top, 0.80 * sy, 1.30 * sy))
        sy_top = (p_cr[1] - p_col[1]) / max(1.0, g_cr[1] - g_col[1])
        sy_top = float(np.clip(sy_top, 0.7 * sy, 1.4 * sy))
        q_waist = np.stack([
            p_col[0] + (px[:, 0] - g_col[0]) * sx,
            p_col[1] + (px[:, 1] - g_col[1]) * sy_top,
        ], axis=1)

        # per-leg alignment below crotch (handles different leg spread angles)
        q = q_waist.copy()
        for side, is_side in (("l", px[:, 0] >= g_cr[0]), ("r", px[:, 0] < g_cr[0])):
            if not is_side.any():
                continue
            g_hem = np.asarray(garment[f"hem_{side}"], dtype=float)
            p_hem = np.asarray(p[f"hem_{side}"], dtype=float)
            g_dy = max(1.0, g_hem[1] - g_cr[1])
            p_dy = max(1.0, p_hem[1] - p_cr[1])
            t_leg = np.clip((px[is_side, 1] - g_cr[1]) / g_dy, 0.0, 1.2)
            # centreline of the leg at fraction t_leg
            g_cx = g_cr[0] + t_leg * (g_hem[0] - g_cr[0])
            p_cx = p_cr[0] + t_leg * (p_hem[0] - p_cr[0])
            leg_y = p_cr[1] + t_leg * p_dy
            leg_x = p_cx + (px[is_side, 0] - g_cx) * sx
            q_leg = np.stack([leg_x, leg_y], axis=1)
            # smooth blend across the crotch transition band
            blend = np.clip((px[is_side, 1] - (g_cr[1] - 0.15 * g_dy)) / max(1.0, 0.30 * g_dy), 0.0, 1.0)
            blend = blend * blend * (3.0 - 2.0 * blend)
            q[is_side] = (1.0 - blend[:, None]) * q_waist[is_side] + blend[:, None] * q_leg
        return q

    # Top / full-body garment
    sx = sy
    if "shoulder_l" in p and "shoulder_r" in p and "shoulder_l" in garment and "shoulder_r" in garment:
        gw_sh = abs(garment["shoulder_l"][0] - garment["shoulder_r"][0])
        pw_sh = abs(p["shoulder_l"][0] - p["shoulder_r"][0])
        if gw_sh > 5.0 and pw_sh > 5.0:
            sx = float(np.clip(pw_sh / gw_sh, 0.85 * sy, 1.25 * sy))
    return np.stack([
        p_col[0] + (px[:, 0] - g_col[0]) * sx,
        p_col[1] + (px[:, 1] - g_col[1]) * sy,
    ], axis=1)


# ------------------------------------------------------------------ self-tests

if __name__ == "__main__":
    # 1. Plain red tee + crisp white print with an interior hole (no sticker halo)
    img = np.zeros((240, 240, 4), np.uint8)
    img[20:220, 20:220] = (200, 35, 35, 255)
    img[70:130, 70:170, :3] = (248, 248, 248)
    img[85:115, 95:145, :3] = (200, 35, 35)  # red cloth inside the white frame
    f = analyse(img)
    assert f.tile is None and f.decals is not None
    assert f.decals[75, 100, 3] > 200, "print rim should be opaque"
    assert f.decals[100, 120, 3] < 40, f"interior background should be transparent (no sticker halo), got {f.decals[100, 120, 3]}"
    assert f.decals[180, 60, 3] == 0
    assert abs(f.colour[0] - 200 / 255) < 0.03
    print("[ok] 1. plain + colourful print (no sticker halo)")

    # 2. Plain white tee + achromatic dark-gray print
    ach = np.zeros((240, 240, 4), np.uint8)
    ach[20:220, 20:220] = (238, 238, 238, 255)
    ach[80:115, 75:165, :3] = (120, 120, 120)  # achromatic text block
    f2 = analyse(ach)
    assert f2.tile is None and f2.decals is not None, "achromatic print missed"
    assert f2.decals[95, 120, 3] > 180
    print("[ok] 2. plain white + achromatic dark-gray print")

    # 3. Plain tee + HUGE graphic print covering >45% of cloth -> MUST stay base + decals (NOT tile!)
    huge = np.zeros((240, 240, 4), np.uint8)
    huge[20:220, 20:220] = (28, 32, 42, 255)  # dark navy tee
    # huge multicolour chest graphic (~49% of cloth area)
    huge[50:190, 50:190, :3] = (230, 180, 40)
    huge[70:170, 70:170, :3] = (210, 50, 60)
    f3 = analyse(huge)
    assert f3.tile is None, "huge graphic print misclassified as repeating tile"
    assert f3.decals is not None and f3.decals[120, 120, 3] > 200
    assert abs(f3.colour[0] - 28 / 255) < 0.06, f"base colour corrupted by huge print: {f3.colour}"
    print("[ok] 3. plain + huge >45% graphic print stays base + decals")

    # 4. Striped cloth with strong lighting gradient -> flattened, period-aligned tile
    yy, xx = np.mgrid[0:260, 0:260]
    stripes = np.zeros((260, 260, 4), np.uint8)
    stripes[20:240, 20:240, 3] = 255
    pat = np.where((yy // 8 % 2)[:, :, None], np.array([30, 50, 170], float), np.array([235, 235, 240], float))
    grad_light = 0.65 + 0.55 * (xx / 260.0)  # strong left-to-right lighting gradient
    stripes[20:240, 20:240, :3] = np.clip(pat[20:240, 20:240] * grad_light[20:240, 20:240, None], 0, 255).astype(np.uint8)
    f4 = analyse(stripes)
    assert f4.tile is not None, "stripes not detected as tile"
    # period is 16 px -> tile height should be a multiple of 16
    assert f4.tile.shape[0] % 16 == 0, f"tile height {f4.tile.shape[0]} not snapped to period 16"
    # flattened illumination: left vs right half mean brightness should be nearly equal
    left_m = f4.tile[:, :f4.tile.shape[1] // 2].mean()
    right_m = f4.tile[:, f4.tile.shape[1] // 2:].mean()
    assert abs(left_m - right_m) < 8.0, f"tile gradient not flattened: {left_m:.1f} vs {right_m:.1f}"
    print(f"[ok] 4. striped + gradient -> flattened period-aligned tile {f4.tile.shape}")

    # 5. Plaid shirt + contrasting yellow chest logo -> BOTH tile AND decals!
    plaid = np.zeros((280, 280, 4), np.uint8)
    plaid[20:260, 20:260, 3] = 255
    yy, xx = np.mgrid[0:280, 0:280]
    base_plaid = np.full((280, 280, 3), (30, 60, 120), dtype=np.uint8)
    base_plaid[(yy % 18) < 5] = (170, 35, 45)
    base_plaid[(xx % 18) < 5] = (170, 35, 45)
    base_plaid[((yy % 18) < 5) & ((xx % 18) < 5)] = (220, 220, 225)
    plaid[20:260, 20:260, :3] = base_plaid[20:260, 20:260]
    plaid[70:98, 155:185, :3] = (245, 220, 20)  # contrasting chest badge
    f5 = analyse(plaid, tags=("plaid",))
    assert f5.tile is not None, "plaid tile missing"
    assert f5.decals is not None and f5.decals[84, 170, 3] > 180, "chest badge on plaid missed"
    assert f5.decals[180, 100, 3] == 0, "plaid pattern leaked into decals"
    print(f"[ok] 5. plaid + contrasting chest logo -> BOTH tile {f5.tile.shape} and decals")

    # 6. photo_coords: top (with refined neckline dip + shoulder width) & legs (with crotch + leg spread)
    alpha_v = np.zeros((200, 200), np.uint8)
    alpha_v[20:180, 40:160] = 255
    alpha_v[20:45, 85:115] = 0  # V-neck dip down to y=45
    gar_top = {"collar": [600.0, 400.0], "hem_l": [650.0, 800.0], "hem_r": [550.0, 800.0],
               "shoulder_l": [680.0, 420.0], "shoulder_r": [520.0, 420.0]}
    fit_top = {"collar": [0.5, 0.10], "hem_l": [0.7, 0.90], "hem_r": [0.3, 0.90],
               "shoulder_l": [0.8, 0.12], "shoulder_r": [0.2, 0.12]}
    q_top = photo_coords(np.array([[600.0, 400.0], [600.0, 800.0]]), gar_top, fit_top, (200, 200),
                         kind="top", photo_alpha=alpha_v)
    assert abs(q_top[0, 1] - 45.0) < 1.5, f"neckline dip not refined: {q_top[0]}"

    gar_leg = {"collar": [600.0, 800.0], "crotch": [600.0, 1000.0],
               "top_l": [670.0, 800.0], "top_r": [530.0, 800.0],
               "hem_l": [700.0, 1600.0], "hem_r": [500.0, 1600.0]}
    fit_leg = {"collar": [0.5, 0.10], "crotch": [0.5, 0.30],
               "top_l": [0.7, 0.10], "top_r": [0.3, 0.10],
               "hem_l": [0.65, 0.90], "hem_r": [0.35, 0.90]}
    q_leg = photo_coords(np.array([[700.0, 1600.0], [500.0, 1600.0]]), gar_leg, fit_leg, (200, 200), kind="legs")
    assert np.allclose(q_leg[0], [130.0, 180.0], atol=2.0), q_leg[0]
    assert np.allclose(q_leg[1], [70.0, 180.0], atol=2.0), q_leg[1]
    print("[ok] 6. photo_coords (top neckline dip + leg spread)")
    print("all fabric.py tests passed")
