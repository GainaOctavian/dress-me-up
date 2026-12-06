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
Also: neck (narrowest row under the head), shoulder width (widest row above
the armpits), thigh (just under the crotch), calf (widest leg row lower
down), inseam (crotch to soles). With the joints of the front photo
(worker/pose.py): arm length (shoulder -> elbow -> wrist) and the upper arm,
forearm and wrist girths from the arm's width across the bone.

Self-check: python -m app.backend.worker.body_measure
"""
import math
from typing import Dict, Optional

import numpy as np

# depth / width of the torso when there's no side photo (adult averages)
DEPTH_RATIO = {"chest": 0.72, "waist": 0.75, "hips": 0.80, "neck": 1.0, "thigh": 1.0, "calf": 1.0}
GIRTHS = ("chest", "waist", "hips", "neck", "thigh", "calf")
# true tape measure / estimate, fitted on 10 Anny bodies (47-130 kg, some
# with local modifiers) rendered front + side against bodies.measurements_cm
# (the renderer's tape: convex hull of a slice). A chest or hip section is
# flatter than an ellipse; the photo's thigh row sits lower than the tape's.
# Spread (1 sd): inseam 1%, waist 2%, neck/hips 4%, chest 3-6%,
# calf/thigh 5-7%, shoulder width 8%.
# ponytail: Anny's shapes, not people: recalibrate with real tape measures
CALIBRATION = {"chest": 1.111, "waist": 1.009, "hips": 1.057, "neck": 0.821, "thigh": 1.188, "calf": 0.915,
               "shoulder_width": 0.786, "inseam": 1.002,  # lengths, front photo only
               # arms: front photo + joints only (the side view hides them against the body)
               "upper_arm": 1.036, "forearm": 0.94, "wrist": 1.026, "arm_length": 1.128}
ARM_AT = {"upper_arm": ("shoulder", "elbow", 0.5), "forearm": ("elbow", "wrist", 0.25),
          "wrist": ("elbow", "wrist", 0.9)}  # where along the bone each girth is taken
MIN_SCORE = 0.3  # pose joints below this are ignored
CALIBRATION_FRONT_ONLY = {"chest": 1.167, "waist": 0.987, "hips": 0.918, "neck": 1.082, "thigh": 1.224, "calf": 0.94}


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


def _across(body: np.ndarray, p, d, limit: int) -> float:
    """Width (px) of the silhouette through point p, perpendicular to the
    direction d; 0 when it can't tell. The bone runs roughly through the
    arm's middle, so one half more than twice the other means the arm lies
    against the body (the inner half runs into the torso): neither twice the
    short half (-14 cm on a 105 kg body) nor the whole run (+17) is right."""
    n = np.array([-d[1], d[0]]) / np.linalg.norm(d)
    halves = []
    for sign in (1, -1):
        for t in range(limit):
            x, y = (np.asarray(p) + sign * t * n).round().astype(int)
            if not (0 <= y < body.shape[0] and 0 <= x < body.shape[1]) or not body[y, x]:
                break
        halves.append(t)
    if min(halves) == 0:
        return 0.0
    return float(sum(halves)) if max(halves) < 2 * min(halves) else 0.0


def _arms(body: np.ndarray, cm: float, h: int, joints: Dict[str, tuple]) -> Dict[str, float]:
    """Arm measurements (cm, uncalibrated) from the pose joints, both arms
    averaged (an arm whose joints the model isn't sure of is skipped)."""
    J = lambda k: np.array(joints[k][:2], float)
    sides = [s for s in "lr" if all(joints[f"{j}_{s}"][2] >= MIN_SCORE for j in ("shoulder", "elbow", "wrist"))]
    if not sides:
        return {}
    out = {"arm_length": np.mean([(np.linalg.norm(J(f"elbow_{s}") - J(f"shoulder_{s}"))
                                   + np.linalg.norm(J(f"wrist_{s}") - J(f"elbow_{s}"))) * cm for s in sides])}
    for name, (a, b, f) in ARM_AT.items():
        widths = []
        for s in sides:
            pa, pb = J(f"{a}_{s}"), J(f"{b}_{s}")
            # median of a few cuts round the spot: one cut can land on a fold
            cuts = [_across(body, pa + (f + df) * (pb - pa), pb - pa, int(0.08 * h)) for df in (-0.04, -0.02, 0, 0.02, 0.04)]
            if np.median(cuts) > 0:
                widths.append(np.median(cuts))
        if widths:
            out[name] = math.pi * np.mean(widths) * cm  # an arm is about round
    return out


def measure(front: np.ndarray, height_cm: float, side: Optional[np.ndarray] = None,
            joints: Optional[Dict[str, tuple]] = None) -> Dict[str, float]:
    """`front`/`side`: alpha masks (uint8) of the person; `joints`: pose.joints
    of the front photo (same pixels). Returns GIRTHS + shoulder_width +
    inseam (+ the arms with joints), each `<name>_cm` (+ the rows used, for
    debugging). Raises MeasureError."""
    body = _silhouette(front, "front")
    top, h, cx = _frame(body)
    cm = height_cm / h
    at = lambda t: top + int(t * h)

    def width(r):
        run = _run_at(body[r], cx)
        return run[1] - run[0] if run else 0

    # 17-28%: above, the shoulders' tops can split from the neck (3 runs);
    # below, the arms lie against the body and the "armpit" is at the hips
    armpit = next((r for r in range(at(0.17), at(0.28))
                   if _run_at(body[r], cx) and len(_runs(body[r])) >= 3), None)
    if armpit is None:
        raise MeasureError("Hold your arms away from your body in the front photo, so they don't touch your sides.")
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

    # legs: the two runs either side of the middle column (hands are further out)
    def legs(r):
        runs = _runs(body[r])
        left = [(s, e) for s, e in runs if e <= cx]
        right = [(s, e) for s, e in runs if s > cx]
        return [run[1] - run[0] for run in (left[-1:] + right[:1])]

    neck = min(range(at(0.10), at(0.20)), key=lambda r: width(r) or h)
    shoulder = max(range(at(0.12), armpit), key=width)
    thigh = crotch + int(0.03 * h)
    calf = max(range(at(0.68), at(0.85)), key=lambda r: max(legs(r), default=0))
    rows = {"chest": chest, "waist": waist, "hips": hips, "neck": neck, "thigh": thigh, "calf": calf}
    front_w = {k: width(r) * cm for k, r in rows.items() if k not in ("thigh", "calf")}
    for k in ("thigh", "calf"):
        lw = legs(rows[k])
        if len(lw) < 2:
            raise MeasureError("Stand with your feet hip-width apart in the front photo.")
        front_w[k] = float(np.mean(lw)) * cm

    out = {}
    for name in GIRTHS:
        w = front_w[name]
        d = depth(rows[name]) if depth else w * DEPTH_RATIO[name]
        if depth and name in ("thigh", "calf"):  # seen from the side the legs overlap: the widest run
            sr = sbody[stop + int((rows[name] - top) / h * sh)]
            d = max((e - s for s, e in _runs(sr)), default=0) * height_cm / sh
        k = (CALIBRATION if depth else CALIBRATION_FRONT_ONLY)[name]
        out[f"{name}_cm"] = round(float(_ellipse(w, d) * k), 1)
    out["shoulder_width_cm"] = round(float(width(shoulder) * cm * CALIBRATION["shoulder_width"]), 1)
    out["inseam_cm"] = round(float((top + h - crotch) * cm * CALIBRATION["inseam"]), 1)
    for name, v in (_arms(body, cm, h, joints) if joints else {}).items():
        out[f"{name}_cm"] = round(float(v * CALIBRATION[name]), 1)
    out["rows"] = {k: (r - top) / h for k, r in {**rows, "armpit": armpit, "crotch": crotch, "shoulder": shoulder}.items()}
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
