"""Body measurements from photos (plan 16a, step 2). Pure numpy/scipy: the
person's silhouette in (alpha of the rembg cutout), girths out; they fill
the "My body" form, the user confirms, the renderer builds the body.

Front photo (required): standing straight, arms slightly away from the
body, feet hip-width apart. Side photo (recommended): standing straight,
arms down. Scale comes from the height the user typed (soles to the top of
the head). No pose model: the silhouette shows where the arms leave the
torso (armpits) and where the legs split (crotch); the torso's narrowest
row between them is the waist, its widest below that the hips. Girth =
ellipse of front width x side depth (no side photo: typical depth ratios).

Self-check: python -m app.backend.worker.body_measure
"""
import math
from typing import Dict, Optional

import numpy as np

# depth / width of the torso when there's no side photo (adult averages)
DEPTH_RATIO = {"chest": 0.72, "waist": 0.75, "hips": 0.80}
# true girth / ellipse estimate, measured on 7 Anny bodies (47-105 kg)
# rendered front + side against their mesh cross-sections: a chest or hip
# section is flatter than an ellipse. Spread per girth ~±3% with a side
# photo; front only is looser (waist ±5%).
# ponytail: Anny's shapes, not people: recalibrate with real tape measures
CALIBRATION = {"chest": 1.095, "waist": 1.036, "hips": 1.093}
CALIBRATION_FRONT_ONLY = {"chest": 1.148, "waist": 1.015, "hips": 0.956}


class MeasureError(ValueError):
    """A photo we can't measure; the message is shown to the user."""


def _silhouette(alpha: np.ndarray, which: str) -> np.ndarray:
    from scipy import ndimage
    mask = alpha > 128
    labels, n = ndimage.label(mask)
    if not n:
        raise MeasureError(f"No one found in the {which} photo.")
    sizes = ndimage.sum(mask, labels, range(1, n + 1))
    order = np.argsort(sizes)[::-1]
    if n > 1 and sizes[order[1]] > 0.2 * sizes[order[0]]:
        raise MeasureError(f"Only one person in the {which} photo, please.")
    body = ndimage.binary_fill_holes(labels == order[0] + 1)
    rows = np.flatnonzero(body.any(axis=1))
    if rows[0] <= 1 or rows[-1] >= body.shape[0] - 2:
        raise MeasureError(f"The {which} photo must show you whole, from head to feet.")
    if rows[-1] - rows[0] < 500:
        raise MeasureError(f"The {which} photo is too small: stand closer or use a bigger photo.")
    return body


def _runs(row: np.ndarray):
    """[(start, end)] of the True runs in a row (end exclusive)."""
    d = np.diff(np.concatenate([[0], row.astype(np.int8), [0]]))
    return list(zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1)))


def _run_at(row: np.ndarray, x: int):
    return next(((s, e) for s, e in _runs(row) if s <= x < e), None)


def _frame(body: np.ndarray):
    rows = np.flatnonzero(body.any(axis=1))
    top, bottom = rows[0], rows[-1]
    h = bottom - top + 1
    band = body[top + int(0.25 * h):top + int(0.45 * h)]
    cx = int(np.median(np.nonzero(band)[1]))  # the torso's middle column
    return top, h, cx


def _ellipse(width: float, depth: float) -> float:
    a, b = width / 2, depth / 2  # Ramanujan's perimeter
    return math.pi * (3 * (a + b) - math.sqrt((3 * a + b) * (a + 3 * b)))


def measure(front: np.ndarray, height_cm: float, side: Optional[np.ndarray] = None) -> Dict[str, float]:
    """`front`/`side`: alpha masks (uint8) of the person. Returns chest_cm,
    waist_cm, hips_cm (+ the rows used, for debugging). Raises MeasureError."""
    body = _silhouette(front, "front")
    top, h, cx = _frame(body)
    cm = height_cm / h
    at = lambda t: top + int(t * h)

    def width(r):
        run = _run_at(body[r], cx)
        return run[1] - run[0] if run else 0

    armpit = next((r for r in range(at(0.15), at(0.45))
                   if _run_at(body[r], cx) and len(_runs(body[r])) >= 3), None)
    if armpit is None:
        raise MeasureError("Hold your arms slightly away from your body in the front photo.")
    crotch = next((r for r in range(at(0.40), at(0.65))
                   if not body[r, cx] and any(e <= cx for s, e in _runs(body[r]))
                   and any(s > cx for s, e in _runs(body[r]))), None)
    if crotch is None:
        raise MeasureError("Stand with your feet hip-width apart in the front photo.")

    span = range(armpit + int(0.05 * h), crotch - int(0.08 * h))
    if len(span) < 5:
        raise MeasureError("We couldn't find your waist: stand straight, facing the camera.")
    waist = min(span, key=width)
    hips = max(range(waist, crotch - int(0.01 * h)), key=width)
    depth = None
    if side is not None:
        sbody = _silhouette(side, "side")
        stop, sh, scx = _frame(sbody)

        def depth(r):  # same height fraction on the side photo, its own scale
            run = _run_at(sbody[stop + int((r - top) / h * sh)], scx)
            return (run[1] - run[0]) * height_cm / sh if run else 0.0

        chest = max(range(armpit, armpit + int(0.12 * h)), key=depth)
        if depth(chest) > 0.95 * width(chest) * cm:
            raise MeasureError("The side photo looks like a front one: turn 90 degrees to the camera.")
    else:
        chest = armpit + int(0.04 * h)

    out = {}
    for name, r in (("chest", chest), ("waist", waist), ("hips", hips)):
        w = width(r) * cm
        d = depth(r) if depth else w * DEPTH_RATIO[name]
        k = (CALIBRATION if depth else CALIBRATION_FRONT_ONLY)[name]
        out[f"{name}_cm"] = round(float(_ellipse(w, d) * k), 1)
    out["rows"] = {"armpit": (armpit - top) / h, "crotch": (crotch - top) / h,
                   "chest": (chest - top) / h, "waist": (waist - top) / h, "hips": (hips - top) / h}
    return out


if __name__ == "__main__":  # self-check on a drawn figure
    H, W = 1000, 600
    yy, xx = np.mgrid[:H, :W]
    fig = np.zeros((H, W), bool)
    fig |= (xx - 300) ** 2 / 50 ** 2 + (yy - 100) ** 2 / 60 ** 2 < 1          # head
    torso_half = np.where(yy < 450, 100 - np.clip(yy - 250, 0, 200) * 0.15, 70 + np.clip(yy - 450, 0, 60) * 0.5)
    fig |= (yy > 160) & (yy < 520) & (np.abs(xx - 300) < torso_half)       # torso: narrow at y 450
    fig |= (yy > 150) & (yy < 175) & (np.abs(xx - 300) < 25)                # neck
    fig |= (yy > 168) & (yy < 200) & (np.abs(xx - 300) < 175)               # shoulders, into the arms
    for s in (-1, 1):
        fig |= (np.abs(xx - (300 + s * (160 + (yy - 180) * 0.3))) < 18) & (yy > 180) & (yy < 520)  # arms out
        fig |= (np.abs(xx - (300 + s * 50)) < 40) & (yy >= 500) & (yy < 990)  # legs apart
    alpha = np.pad(fig, 5).astype(np.uint8) * 255
    m = measure(alpha, 180)
    assert 0.15 < m["rows"]["armpit"] < 0.3 and 0.45 < m["rows"]["crotch"] < 0.55, m
    assert abs(m["rows"]["waist"] - 0.43) < 0.02 and m["waist_cm"] < min(m["hips_cm"], m["chest_cm"]), m
    for bad, msg in ((np.zeros((900, 500), np.uint8), "No one"), (alpha[60:], "head to feet")):
        try:
            measure(bad, 180)
            raise AssertionError("should fail")
        except MeasureError as e:
            assert msg in str(e), e
    print("ok", {k: v for k, v in m.items() if k != "rows"})
