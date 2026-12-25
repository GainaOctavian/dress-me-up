"""The garment's cut, read off its photo: how long it is, where the sleeves end,
how its width runs from the chest (or hips) down. `outfit3d.tailored` cuts the
type's 3D model to it, so two sweaters of one type stop looking the same.

A photo has no scale, but one width of a garment laid flat is known: half the
girth of the type's 3D model there (chest for tops and dresses, hips for
trousers, waist for skirts). Everything else follows in metres.
The guess is a few cm off (a boxy tee reads short), so `settle` only moves
away from the type's own cut by what goes past a tolerance.

Pure numpy on the cutout's alpha, no model; self-check: `python -m app.backend.renderer.shape`.
"""
from dataclasses import dataclass
from typing import Optional

import numpy as np

SOLID = 200  # same as the worker's anchors: ignores soft edges


@dataclass(frozen=True)
class Shape:
    """Metres on the garment laid flat."""
    length: Optional[float]        # shoulder line -> hem; trousers: crotch -> hem along the leg; skirts: all of it
    sleeve: Optional[float] = None  # shoulder joint -> cuff; None: no sleeve told apart from the torso
    widths: tuple = ()             # ((share of the way ref -> hem, width / reference width), ...)
    ref: float = 0.0               # shoulder line -> the reference width


LONGEST_SLEEVE = 0.80  # past it the scale is wrong: a person, a sleeve that isn't one
SHOULDER = 0.6         # the shoulder line is read this share of the way out to the joint


def _rows(m: np.ndarray, c: int):
    """Per row: [left, right) of the run round column c. A narrow gap near the
    middle is an open front, not the end of the garment."""
    h, w = m.shape
    lo, hi = np.zeros(h, int), np.zeros(h, int)
    for y in range(h):
        x = np.flatnonzero(m[y])
        if not len(x):
            continue
        cut = np.flatnonzero(np.diff(x) > 1)
        cut = cut[(x[cut] < c - 0.15 * w) | (x[cut + 1] > c + 0.15 * w)]
        starts, ends = np.r_[x[0], x[cut + 1]], np.r_[x[cut], x[-1]] + 1
        i = np.flatnonzero((starts <= c) & (ends > c))
        if len(i):
            lo[y], hi[y] = starts[i[0]], ends[i[0]]
    return lo, hi


def _median(a: np.ndarray, k: int) -> np.ndarray:
    k = max(1, k) | 1
    return np.median(np.lib.stride_tricks.sliding_window_view(np.pad(a, k // 2, mode="edge"), k), axis=1)


def _profile(width: np.ndarray, y0: int, y1: int, ref: float) -> tuple:
    """Widths from y0 to y1 as shares of ref; the very end is left out (curved hems)."""
    out = []
    for t in (0.0, 0.25, 0.5, 0.75, 0.93):
        y = y0 + t * (y1 - y0)
        k = max(1, int(0.03 * (y1 - y0)))
        out.append((t, float(np.median(width[max(y0, int(y) - k):int(y) + k + 1])) / ref))
    return tuple(out)


def _crop(alpha: np.ndarray) -> Optional[np.ndarray]:
    m = alpha > SOLID
    ys, xs = np.nonzero(m)
    if len(ys) < 400:
        return None
    m = m[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    return m if min(m.shape) >= 40 else None


def top(alpha: np.ndarray, chest: float, joint: float, sleeved: bool) -> Optional[Shape]:
    """A top, jacket, coat or dress. `chest`: its flat width there in metres,
    `joint`: the shoulder joint's distance from the middle of the body.
    `sleeved`: the type has long sleeves (None: no sleeves at all); if none
    show apart from the torso they are laid on it, and it can't be measured."""
    m = _crop(alpha)
    if m is None or chest <= 0:
        return None
    h, _ = m.shape
    c = int(np.median(np.nonzero(m[h // 2:])[1]))
    lo, hi = _rows(m, c)
    width = _median((hi - lo).astype(float), h // 60)
    k = max(2, h // 16)  # wide enough for a short sleeve's slanted edge
    ys = np.arange(int(0.10 * h), int(0.70 * h))
    drop = width[ys - k] - width[ys + k]
    y = int(ys[np.argmax(drop)])
    apart = sleeved is not None and drop.max() > 0.15 * width[y + k] and width[y + k] > 0
    if apart:  # below the armpits the sleeves no longer touch the torso
        pit = y - k + int(np.argmax(width[y - k:y + k + 1] <= 1.03 * width[y + k]))
    else:
        if sleeved:
            return None
        upper = width[:int(0.45 * h)]
        pit = int(np.argmax(upper >= 0.95 * upper.max()))
    ref = float(np.median(width[pit:pit + max(3, int(0.06 * h))]))
    if ref < 15:
        return None
    scale = chest / ref
    mid = m[:, max(0, c - int(0.35 * ref)):c + int(0.35 * ref)]
    rows = np.flatnonzero(mid.any(axis=1))
    if not len(rows):
        return None
    hem_y = int(rows[-1])
    if hem_y - pit < 0.05 * h:
        return None

    def surface(col):  # first garment row in that column
        r = np.flatnonzero(m[:, int(np.clip(col, 0, m.shape[1] - 1))])
        return int(r[0]) if len(r) else h
    neck, tip = ([surface(c + sign * share * joint / scale) for sign in (1, -1)] for share in (SHOULDER, 1.0))
    # a hood or a high collar stands on the shoulders: no telling where they are
    slope = (np.mean(tip) - np.mean(neck)) * scale / ((1 - SHOULDER) * joint)
    hooded = sleeved and slope > 1.5
    top_y = float(np.mean(neck))
    if top_y >= pit:
        return None

    sleeve = None
    if apart:
        yy, xx = np.nonzero(m)
        ends = []
        below = yy > pit  # there the torso's own run is known: a flared hem isn't a sleeve
        for sign in (1, -1):
            out = sign * (xx - c) > 0.53 * ref
            out &= ~below | ((hi[yy] > lo[yy]) & ((xx >= hi[yy]) if sign > 0 else (xx < lo[yy])))
            col = int(np.clip(c + sign * joint / scale, 0, m.shape[1] - 1))
            start = np.flatnonzero(m[:, col])
            if out.sum() < 0.015 * len(xx) or not len(start):
                continue
            p = np.stack([xx[out], yy[out]], 1).astype(float)
            d = np.linalg.norm(p - (col, start[0]), axis=1)
            cuff = p[d > 0.9 * d.max()].mean(axis=0)
            ends.append(float(np.linalg.norm(cuff - (col, start[0]))) / 0.96 * scale)
        if len(ends) == 2 and max(ends) < 1.25 * min(ends):
            sleeve = sum(ends) / 2
            if sleeve > LONGEST_SLEEVE:
                return None
    return Shape(None if hooded else (hem_y - top_y) * scale, sleeve,
                 _profile(width, pit, hem_y, ref), (pit - top_y) * scale)


def legs(alpha: np.ndarray, hips: float) -> Optional[Shape]:
    """Trousers or shorts, from behind or in front with the legs apart.
    `hips`: their flat width there in metres."""
    m = _crop(alpha)
    if m is None or hips <= 0:
        return None
    h, w = m.shape
    x = np.arange(w)
    left = np.where(m.any(axis=1), m.argmax(axis=1), 0)
    right = np.where(m.any(axis=1), w - m[:, ::-1].argmax(axis=1), 0)
    c = int(np.median((left + right) / 2))
    # the crotch: the first gap near the middle that stays open for a while
    # (the ankles may touch again further down)
    near = slice(max(0, c - w // 6), c + w // 6)
    inside = (x >= left[:, None]) & (x < right[:, None])
    gap = (inside & ~m)[:, near].any(axis=1)  # a waist narrower than `near` isn't one
    long = max(4, int(0.07 * h))
    runs = np.lib.stride_tricks.sliding_window_view(gap, long).all(axis=1)
    if not runs.any() or not 0.12 * h < int(np.argmax(runs)) < 0.93 * h:
        return None
    crotch = int(np.argmax(runs))
    extent = _median((right - left).astype(float), h // 60)
    ref = float(np.median(extent[max(0, crotch - max(3, h // 25)):crotch]))
    if ref < 15:
        return None
    scale = hips / ref
    open_ = np.flatnonzero(gap[crotch:])
    split = np.interp(np.arange(h - crotch), open_,
                      [np.median(np.flatnonzero((inside & ~m)[crotch + y, near])) + near.start for y in open_])
    lengths, profiles = [], []
    for side in (x[None, :] < split[:, None], x[None, :] >= split[:, None]):
        leg = m[crotch:] & side
        rows = np.flatnonzero(leg.any(axis=1))
        if len(rows) < 5:
            return None
        end = int(rows[-1])
        wide = leg.sum(axis=1).astype(float)
        mids = [np.flatnonzero(leg[r]).mean() for r in (rows[len(rows) // 20], rows[-max(1, len(rows) // 20) - 1])]
        lengths.append(float(np.hypot(end, mids[1] - mids[0])) * scale)
        profiles.append(_profile(_median(wide, h // 60), 0, end, ref))
    if max(lengths) > 1.3 * min(lengths):
        return None  # one leg folded, or seen from the side
    widths = tuple((a[0], (a[1] + b[1]) / 2) for a, b in zip(*profiles))
    return Shape(sum(lengths) / 2, None, widths, crotch * scale)


def skirt(alpha: np.ndarray, waist: float) -> Optional[Shape]:
    """`waist`: its flat width at the waistband in metres."""
    m = _crop(alpha)
    if m is None or waist <= 0:
        return None
    h, w = m.shape
    lo, hi = _rows(m, int(np.median(np.nonzero(m)[1])))
    width = _median((hi - lo).astype(float), h // 60)
    ref = float(np.median(width[h // 50:max(h // 50 + 3, h // 12)]))
    if ref < 15:
        return None
    return Shape(h * waist / ref, None, _profile(width, 0, h - 1, ref), 0.0)


def settle(own: float, seen: float, tolerance: float, most: float) -> float:
    """`own` (the type's cut) moved toward what the photo shows: only by what
    is past the tolerance, and `most` at the most."""
    d = seen - own
    return own + float(np.sign(d) * min(max(abs(d) - tolerance, 0.0), most))


def half_girth(v: np.ndarray, z: float, thick: float = 0.02) -> float:
    """Half the girth of the slice at height z (an ellipse of its width and
    depth) = the width of a garment that size laid flat. 0: nothing there."""
    p = v[np.abs(v[:, 2] - z) < thick]
    if len(p) < 6:
        return 0.0
    a, b = np.ptp(p[:, 0]) / 2, np.ptp(p[:, 1]) / 2
    return float(np.pi / 2 * (3 * (a + b) - np.sqrt((3 * a + b) * (a + 3 * b))))


def boxy(own: float, seen: float) -> float:
    """A photo that reads shorter than the type's cut is a short garment or a
    wide one (its width was taken as the type's): how much wider, half the way."""
    return float(np.clip(np.sqrt(own / max(seen, 1e-3)) if seen < own - 0.05 else 1.0, 1.0, 1.2))


def widen(seen: tuple, model: list, slimmest: float = 0.75) -> list:
    """How much wider (1 = as it is) the model has to be at each of the
    profile's heights to run like the photo. `model`: its own half girths there."""
    if not seen or not model[0]:
        return []
    out = []
    for i, ((_, w), g) in enumerate(zip(seen, model)):
        if i and i == len(seen) - 1 and (g < 0.8 * model[i - 1] or w < 0.85 * seen[i - 1][1]):
            out.append(out[-1])  # a curved hem: its corners end higher, that isn't the width
            continue
        f = settle(1.0, w / (g / model[0]), 0.06, 0.6) if g else 1.0
        out.append(float(np.clip(f, slimmest, 1.6)))
    out[0] = 1.0  # the reference itself
    return out


if __name__ == "__main__":
    from PIL import Image, ImageDraw

    def photo(*polys, size=(1000, 1200)):
        im = Image.new("L", size, 0)
        d = ImageDraw.Draw(im)
        for p in polys:
            d.polygon(p, fill=255)
        return np.asarray(im)

    # 1 px = 1 mm. A tee: 520 wide, 700 long, sleeves of ~220 along the arm
    body = [(240, 100), (760, 100), (760, 800), (240, 800)]
    tee = photo(body, [(700, 100), (860, 260), (760, 360), (700, 300)], [(300, 100), (140, 260), (240, 360), (300, 300)])
    s = top(tee, 0.52, 0.17, False)
    assert abs(s.length - 0.70) < 0.01 and 0.17 < s.sleeve < 0.30, s
    assert all(abs(w - 1) < 0.05 for _, w in s.widths), s
    # long sleeves hanging beside the body
    long = photo(body, [(700, 100), (760, 100), (930, 680), (840, 700), (740, 330)],
                 [(300, 100), (240, 100), (70, 680), (160, 700), (260, 330)])
    assert 0.55 < top(long, 0.52, 0.17, True).sleeve < 0.68
    # laid on the torso they can't be told apart: say nothing rather than guess
    assert top(photo(body), 0.52, 0.17, True) is None
    # an A-line dress, no sleeves; an open jacket's gap doesn't matter
    dress = top(photo([(300, 100), (700, 100), (760, 300), (960, 1150), (40, 1150), (240, 300)]), 0.5, 0.17, False)
    assert dress.sleeve is None and dress.widths[-1][1] > 1.4 and dress.widths[-1][1] > dress.widths[1][1]
    gap = long.copy()
    gap[300:, 480:520] = 0
    s = top(gap, 0.52, 0.17, True)
    assert abs(s.length - 0.70) < 0.02, s
    # trousers 520 wide at the hips, inseam 780, narrowing to 200 at the hem
    t = photo([(250, 50), (750, 50), (760, 300), (720, 1080), (520, 1080), (500, 300), (480, 1080), (280, 1080), (240, 300)])
    s = legs(t, 0.52)
    assert abs(s.length - 0.78) < 0.04 and abs(s.widths[-1][1] - 0.40) < 0.04, s
    assert legs(photo([(250, 50), (750, 50), (750, 600), (250, 600)]), 0.52) is None
    s = skirt(photo([(350, 100), (650, 100), (850, 700), (150, 700)]), 0.36)
    assert abs(s.length - 0.72) < 0.08 and s.widths[-1][1] > 1.8, s
    assert settle(0.6, 0.63, 0.05, 0.3) == 0.6 and abs(settle(0.6, 0.4, 0.05, 0.3) - 0.45) < 1e-9
    assert abs(settle(0.6, 2.0, 0.05, 0.3) - 0.9) < 1e-9
    a = np.linspace(0, 2 * np.pi, 80)
    ring = np.stack([0.15 * np.cos(a), 0.15 * np.sin(a), 0 * a], 1)
    assert abs(half_girth(ring, 0.0) - np.pi * 0.15) < 0.002
    # a shirt tail flaring past the chest isn't a sleeve; a hood hides the shoulders, not the sleeves
    tail = photo([(240, 100), (760, 100), (750, 500), (850, 700), (850, 800), (150, 800), (150, 700), (250, 500)],
                 [(700, 100), (860, 260), (760, 360), (700, 300)], [(300, 100), (140, 260), (240, 360), (300, 300)])
    assert 0.17 < top(tail, 0.52, 0.17, False).sleeve < 0.30
    hood = np.vstack([np.zeros((250, 1000), long.dtype), long[100:1050]])
    hood[20:260, 340:660] = 255
    s = top(hood, 0.52, 0.17, True)
    assert s.length is None and 0.55 < s.sleeve < 0.72, s
    # a person: the "sleeve" can't be a metre long
    assert top(photo([(240, 100), (760, 100), (760, 1150), (240, 1150)], [(700, 100), (760, 100), (930, 1000), (840, 1020), (770, 330)],
                     [(300, 100), (240, 100), (70, 1000), (160, 1020), (230, 330)]), 0.56, 0.17, True) is None
    # legs that touch again at the ankles
    bow = photo([(300, 50), (700, 50), (950, 600), (700, 1150), (500, 1050), (300, 1150), (50, 600)])
    d = Image.fromarray(bow)
    ImageDraw.Draw(d).polygon([(500, 350), (680, 650), (500, 1000), (320, 650)], fill=0)
    s = legs(np.asarray(d), 0.52)
    assert s and s.ref < s.length, s
    assert widen(((0, 1.0), (1, 1.5)), [0.5, 0.5]) == [1.0, 1.44] and widen(((0, 1.0), (1, 1.5)), [0.4, 0.6]) == [1.0, 1.0]
    assert widen(((0, 1.0), (0.75, 1.0), (0.93, 0.7)), [0.5, 0.5, 0.5]) == [1.0, 1.0, 1.0]  # rounded hem
    assert top(tee, 0.0, 0.17, False) is None and legs(t, 0.0) is None  # a model with nothing at that height
    assert boxy(0.7, 0.68) == 1.0 and 1.1 < boxy(0.7, 0.5) <= 1.2 and boxy(0.5, 0.7) == 1.0
    print("shape.py self-tests passed")
