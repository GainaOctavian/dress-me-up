"""Bodies garments are put on (plans 12, 14, 16): Anny (Z up, front = -Y,
.L = +X) shaped by its phenotype, posed, rendered from the front with a
transparent background, plus keypoints projected with the same camera.

Used offline for the built-in mannequins (app/infra/body-assets/
render_bodies.py) and online for the user's own body (`build`, a
`body_build` job): `fit_phenotype` turns their measurements into Anny's
phenotype (plan 16a: only their proportions are used, never a photo).
Poses (plan 14) are built on top of neutral; the spine never moves, so the
torso outline keypoints come from neutral and only joints/feet are re-read.
"""
import math
import os
from functools import lru_cache
from typing import Dict, Optional

import numpy as np

SIZE = (1200, 1800)  # px, 2:3
# Same camera for every body: same scale, feet on the same baseline
# m shown top to bottom: up to ~2.03 m tall, arms out to 1.40 m (1.85 cut
# off users over ~1.79 m and wide A-poses)
WORLD_H = 2.10
FLOOR_Y = 0.97  # image y (0..1) of the soles
POSES = ["neutral", "relaxed", "hand_on_hip", "walk"]
GENDER = {"male": 0.0, "female": 1.0}  # Anny's gender value


@lru_cache(maxsize=1)
def model():
    import anny
    import torch
    torch.set_num_threads(int(os.getenv("RENDER_THREADS", "8")))
    # local modifiers + extrapolation: user bodies past Anny's own range (plan 16)
    return anny.Anny(local_changes="default", extrapolate_phenotypes=True).to(dtype=torch.float32)


def bone(name: str) -> int:
    return model().bone_labels.index(name)


def rot(axis: str, deg: float):
    import torch
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    i, j = {"x": (1, 2), "y": (2, 0), "z": (0, 1)}[axis]
    r = torch.eye(4)
    r[i, i], r[i, j], r[j, i], r[j, j] = c, -s, s, c
    return r


def run(pheno, pose):
    out = model()(pose_parameters=pose[None], **kwargs(pheno))
    return out["vertices"][0].numpy(), out["bone_poses"][0, :, :3, 3].numpy()


def straighten_arms(pheno):
    """Anny's rest pose is an A-pose with forearms bent forward. Rotate each
    forearm (local x, then z) so the wrist continues the upper-arm line:
    a flat arm in the image plane is what 2D sleeves can follow."""
    import torch
    pose = torch.eye(4)[None].repeat(model().bone_count, 1, 1)
    for side in ("L", "R"):
        fore = bone(f"lowerarm01.{side}")

        def miss(ax, az):
            pose[fore] = rot("x", ax) @ rot("z", az)
            _, j = run(pheno, pose)
            sh, el, wr = j[bone(f"upperarm01.{side}")], j[fore], j[bone(f"wrist.{side}")]
            d = (el - sh) / np.linalg.norm(el - sh)
            return np.linalg.norm(wr - (el + d * np.linalg.norm(wr - el)))

        ax = az = 0.0
        for step in (8, 2, 0.5):  # coordinate descent, coarse to fine
            for _ in range(2):
                ax = min((ax + k * step for k in range(-4, 5)), key=lambda a: miss(a, az))
                az = min((az + k * step for k in range(-4, 5)), key=lambda a: miss(ax, a))
        print(f"  forearm.{side}: x={ax} z={az} miss={miss(ax, az) * 100:.1f}cm")
        pose[fore] = rot("x", ax) @ rot("z", az)
    return pose


def torso_section(mesh, z):
    """Closed torso outline at height z (the loop around x=0, arms dropped)."""
    sec = mesh.section(plane_origin=[0, 0, z], plane_normal=[0, 0, 1])
    loops = [np.asarray(d) for d in sec.discrete] if sec else []
    loops = [l for l in loops if l[:, 0].min() < 0 < l[:, 0].max()]
    return max(loops, key=lambda l: np.ptp(l[:, 0]), default=None)


def keypoints(verts, faces, j):
    import trimesh
    mesh = trimesh.Trimesh(verts, faces, process=False)
    J = lambda b: j[bone(b)]
    z_top, z_floor = verts[:, 2].max(), verts[:, 2].min()
    z_hip = (J("upperleg01.L")[2] + J("upperleg01.R")[2]) / 2
    z_sh = (J("upperarm01.L")[2] + J("upperarm01.R")[2]) / 2

    # crotch: highest point of the gap between the legs
    mid = verts[(np.abs(verts[:, 0]) < 0.01) & (verts[:, 2] < z_hip) & (verts[:, 2] > J("lowerleg01.L")[2])]
    z_crotch = mid[:, 2].min()

    # waist: narrowest torso between hips and chest; chest: widest-front
    # point (max depth) in the upper torso
    def sections(lo, hi):
        secs = [(z, torso_section(mesh, z)) for z in np.linspace(lo, hi, 30)]
        return [(z, s) for z, s in secs if s is not None]

    torso = z_sh - z_hip
    z_waist, waist = min(sections(z_hip + 0.15 * torso, z_hip + 0.5 * torso),
                         key=lambda t: np.ptp(t[1][:, 0]))
    upper = sections(z_waist + 0.08, z_sh - 0.06)
    z_chest, chest = max(upper, key=lambda t: np.ptp(t[1][:, 1]))
    hips = torso_section(mesh, z_hip - 0.04)

    def edges(name, z, s):
        return {f"{name}_r": [s[:, 0].min(), z], f"{name}_l": [s[:, 0].max(), z]}

    pts = {
        "head_top": [0.0, z_top],
        "eye_l": J("eye.L")[[0, 2]], "eye_r": J("eye.R")[[0, 2]],
        "neck": J("neck01")[[0, 2]],
        "chest": [0.0, z_chest], "waist": [0.0, z_waist],
        "crotch": [0.0, z_crotch],
        **edges("chest", z_chest, chest), **edges("waist", z_waist, waist),
        **edges("hip", z_hip - 0.04, hips),
    }
    pts.update(joint_points(verts, j))

    return {k: np.asarray(v, dtype=float) for k, v in pts.items()}


def joint_points(verts, j):
    """Pose-dependent keypoints: joints, head top, and each foot's own sole
    (in a walk one foot is lifted)."""
    J = lambda b: j[bone(b)]
    pts = {"head_top": [0.0, verts[:, 2].max()],
           "eye_l": J("eye.L")[[0, 2]], "eye_r": J("eye.R")[[0, 2]],
           "neck": J("neck01")[[0, 2]]}
    for name, b in (("shoulder", "upperarm01"), ("elbow", "lowerarm01"),
                    ("wrist", "wrist"), ("hip_joint", "upperleg01"),
                    ("knee", "lowerleg01"), ("ankle", "foot")):
        pts[f"{name}_l"] = J(f"{b}.L")[[0, 2]]
        pts[f"{name}_r"] = J(f"{b}.R")[[0, 2]]
    for side in ("l", "r"):
        half = verts[(verts[:, 0] > 0) == (side == "l")]
        sole = half[:, 2].min()
        foot = half[half[:, 2] < sole + 0.03]
        pts[f"heel_{side}"] = [foot[:, 0].mean(), sole]
        pts[f"toe_{side}"] = [foot[np.argmin(foot[:, 1]), 0], sole]
    return {k: np.asarray(v, dtype=float) for k, v in pts.items()}


def turn(pose, b, side, axis, deg):
    """Local rotation on top of the current pose; .R mirrors y/z."""
    i = bone(f"{b}.{side}")
    pose[i] = pose[i] @ rot(axis, -deg if side == "R" and axis in "yz" else deg)


def reach(pheno, pose, side, target):
    """Bend the forearm so the wrist lands on `target` (coordinate descent
    over its three axes; the shoulder stays where the caller put it)."""
    fore = bone(f"lowerarm01.{side}")
    base_fore = pose[fore].clone()
    s = 1 if side == "L" else -1

    def miss(a):
        pose[fore] = base_fore @ rot("x", a[0]) @ rot("y", s * a[1]) @ rot("z", s * a[2])
        return np.linalg.norm(run(pheno, pose)[1][bone(f"wrist.{side}")] - target)

    a = [0.0] * 3
    for step in (32, 8, 2, 0.5):
        for _ in range(2):
            for k in range(3):
                a[k] = min((a[k] + d * step for d in range(-4, 5)),
                           key=lambda v: miss(a[:k] + [v] + a[k + 1:]))
    print(f"  reach.{side}: {a} miss={miss(a) * 100:.1f}cm")


def make_pose(pheno, name, neutral_pts, straight=None):
    """`straight`: straighten_arms(pheno), when the caller already has it."""
    pose = (straight if straight is not None else straighten_arms(pheno)).clone()
    if name == "relaxed":
        for s in "LR":
            turn(pose, "upperarm01", s, "y", 28)
    elif name == "hand_on_hip":
        turn(pose, "upperarm01", "R", "y", 28)
        turn(pose, "upperarm01", "L", "y", -8)  # elbow out
        hip = neutral_pts["hip_l"]
        reach(pheno, pose, "L", np.array([hip[0] + 0.03, 0.0, hip[1] + 0.06]))
    elif name == "walk":
        turn(pose, "upperleg01", "L", "x", -18)  # left leg forward, knee bent
        turn(pose, "lowerleg01", "L", "x", 22)
        turn(pose, "upperleg01", "R", "x", 10)   # right leg back
        turn(pose, "lowerleg01", "R", "x", 8)
        for s in "LR":
            turn(pose, "upperarm01", s, "y", 26)
        turn(pose, "upperarm01", "L", "x", 15)   # arms swing opposite to legs
        turn(pose, "upperarm01", "R", "x", -15)
    return pose


def render(verts, faces, path):
    """Front orthographic Cycles render; returns the camera's world box."""
    import bpy  # after torch (Anny): bpy needs the OpenMP runtime torch loads
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene

    mesh = bpy.data.meshes.new("body")
    mesh.from_pydata(verts.tolist(), [], faces.tolist())
    mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
    mesh.update()
    mat = bpy.data.materials.new("matte")
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (0.5, 0.5, 0.53, 1)
    bsdf.inputs["Roughness"].default_value = 0.85
    mesh.materials.append(mat)
    scene.collection.objects.link(bpy.data.objects.new("body", mesh))

    lo, hi = verts.min(0), verts.max(0)
    world_h, world_w = WORLD_H, WORLD_H * SIZE[0] / SIZE[1]
    cx, cz = 0.0, lo[2] + (FLOOR_Y - 0.5) * world_h
    assert hi[2] < cz + world_h / 2 and max(-lo[0], hi[0]) < world_w / 2, "body outside frame"
    cam = bpy.data.cameras.new("cam")
    cam.type, cam.ortho_scale = "ORTHO", world_h  # ortho_scale = larger side
    cam_obj = bpy.data.objects.new("cam", cam)
    cam_obj.location = (cx, -5, cz)
    cam_obj.rotation_euler = (math.pi / 2, 0, 0)  # look +Y, Z up
    scene.collection.objects.link(cam_obj)
    scene.camera = cam_obj

    for name, energy, rx, rz in (("key", 2.2, 55, -30), ("rim", 0.8, 110, 160)):
        sun = bpy.data.lights.new(name, "SUN")
        sun.energy, sun.angle = energy, math.radians(20)
        obj = bpy.data.objects.new(name, sun)
        obj.rotation_euler = (math.radians(rx), 0, math.radians(rz))
        scene.collection.objects.link(obj)
    scene.world = bpy.data.worlds.new("world")
    scene.world.use_nodes = True
    scene.world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.18, 0.18, 0.2, 1)

    r = scene.render
    r.engine = "CYCLES"
    scene.cycles.device, scene.cycles.samples = "CPU", 64
    r.threads_mode, r.threads = "FIXED", int(os.getenv("RENDER_THREADS", "8"))
    r.resolution_x, r.resolution_y, r.resolution_percentage = *SIZE, 100
    r.film_transparent = True
    r.image_settings.file_format, r.image_settings.color_mode = "PNG", "RGBA"
    scene.view_settings.view_transform = "Standard"
    r.filepath = os.path.abspath(path)
    bpy.ops.render.render(write_still=True)
    return cx, cz, world_w, world_h


def to_image(p, cx, cz, w, h):
    """World (x, z) -> image 0..1 (x right, y down). Camera looks +Y, so the
    body's left (+X) is on the image's right."""
    return [round(float((p[0] - cx) / w + 0.5), 4), round(float(0.5 - (p[1] - cz) / h), 4)]


def build(pheno: Dict[str, float], out_dir: str) -> dict:
    """Every pose of one body: <out_dir>/<pose>.png + <pose>.pose.npy (Anny
    pose params, re-read by the 3D renderer). Returns {measurements_cm,
    poses: {pose: {size, keypoints}}} (bodies.json / Body doc shape)."""
    faces = model().faces.numpy()
    os.makedirs(out_dir, exist_ok=True)
    straight = straighten_arms(pheno)  # every pose starts from it
    # a broad body spreads its A-pose arms past the frame's sides: bring
    # them down 4 degrees at a time until it fits (every pose starts here)
    for _ in range(8):
        verts, _ = run(pheno, straight)
        if max(-verts[:, 0].min(), verts[:, 0].max()) < WORLD_H * SIZE[0] / SIZE[1] / 2 - 0.02:
            break
        for s in "LR":
            turn(straight, "upperarm01", s, "y", 4)
    poses, neutral = {}, None
    for name in POSES:
        pose = straight.clone() if name == "neutral" else make_pose(pheno, name, neutral, straight)
        verts, joints = run(pheno, pose)
        np.save(f"{out_dir}/{name}.pose.npy", pose.numpy())
        if name == "neutral":
            neutral = keypoints(verts, faces, joints)
            pts = neutral
        else:
            pts = {**neutral, **joint_points(verts, joints)}
        box = render(verts, faces, f"{out_dir}/{name}.png")
        poses[name] = {"size": list(SIZE), "keypoints": {k: to_image(v, *box) for k, v in pts.items()}}
        print(" ", name, "rendered", flush=True)
    measures = {k: v for k, v in measurements_cm(pheno).items() if k != "mass"}  # the tailor's tape (plan 16)
    return {"measurements_cm": measures, "poses": poses}


# ---------------------------------------------------------------- plan 16a
# A body's shape = one flat dict: Anny's global phenotype (gender, height,
# weight, ...; extrapolated past 0..1) plus MakeHuman's local "measure"
# modifiers (measure-waist-circ-incr, ...). `kwargs` splits it for Anny.
FIT = ["height", "weight", "muscle", "proportions"]  # global, what the main measurements move
WEIGHT_MAX = 3.0  # extrapolated: Anny's own range (1.0) stopped around BMI 35-37
AVERAGE_BMI = 22.5  # what Anny's average body (weight 0.5) stands for

# measurement -> the local modifier(s) that move it, and the girth/length it is
# (tape measure: convex hull of a slice, so it bridges hollows like a tape)
LOCAL = {
    "chest": ["measure-bust-circ-incr"],
    "underbust": ["measure-underbust-circ-incr"],
    "waist": ["measure-waist-circ-incr"],
    "belly": ["stomach-pregnant-incr"],
    "hips": ["measure-hips-circ-incr"],
    "neck": ["measure-neck-circ-incr", "neck-scale-horiz-incr", "neck-scale-depth-incr"],
    "shoulder_width": ["measure-shoulder-dist-incr"],
    "upper_arm": ["measure-upperarm-circ-incr"],
    "forearm": ["l-lowerarm-muscle-incr", "r-lowerarm-muscle-incr"],  # fat-incr also swells the wrist
    "wrist": ["measure-wrist-circ-incr"],
    "arm_length": ["measure-upperarm-length-incr", "measure-lowerarm-length-incr"],
    "thigh": ["measure-thigh-circ-incr", "l-upperleg-fat-incr", "r-upperleg-fat-incr"],
    "calf": ["measure-calf-circ-incr"],  # turns back past ~1.5: see UPPER
    "inseam": ["measure-upperleg-height-incr", "measure-lowerleg-height-incr"],
}
MEASUREMENTS = ["height", *LOCAL]
UPPER = {"calf": 1.5}  # modifiers that stop growing early (default 3)
SHOULDER_K, ARM_K = 1.31, 1.17  # ponytail: joint distances scaled to tailor averages; per-person offsets would need landmarks  # what `measure` returns (m), besides mass (kg)


def kwargs(pheno: Dict[str, float]) -> dict:
    """A shape dict -> Anny's phenotype_kwargs + local_changes_kwargs."""
    local = set(model().local_change_labels)
    return {"phenotype_kwargs": {k: v for k, v in pheno.items() if k not in local},
            "local_changes_kwargs": {k: v for k, v in pheno.items() if k in local}}


@lru_cache(maxsize=1)
def _segment_of():
    """Each vertex's body part, from Anny's skinning (the bone that moves it
    most): nearest-bone geometry gave the chest's sides to the arms and
    left the biceps slice empty."""
    m = model()
    main = m.vertex_bone_indices.numpy()[np.arange(m.vertex_bone_indices.shape[0]),
                                         m.vertex_bone_weights.numpy().argmax(axis=1)]
    out = []
    for label in (m.bone_labels[i] for i in main):
        side = label[-1] if label[-2:] in (".L", ".R") else ""
        for prefix, seg in (("upperarm", "upperarm"), ("lowerarm", "lowerarm"), ("upperleg", "upperleg"),
                            ("lowerleg", "lowerleg"), ("neck", "neck")):
            if label.startswith(prefix):
                out.append(f"{seg}.{side}" if side else seg)
                break
        else:
            out.append("torso" if label.split(".")[0] in TORSO_BONES else "other")
    return np.array(out, dtype=object)


TORSO_BONES = {"root", "pelvis", "spine01", "spine02", "spine03", "spine04", "spine05", "clavicle",
               "shoulder01", "breast"}


def _tape(v, p, n, band=0.012):
    """Tape-measure girth (m) of the vertices `v` round the plane (p, n)."""
    from scipy.spatial import ConvexHull
    n = n / np.linalg.norm(n)
    s = v[np.abs((v - p) @ n) < band]
    e1 = np.cross(n, [0, 0, 1] if abs(n[2]) < 0.9 else [1, 0, 0])
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(n, e1)
    pts = np.stack([(s - p) @ e1, (s - p) @ e2], axis=1)
    angles = np.sort(np.arctan2(pts[:, 1], pts[:, 0]))
    gap = np.diff(np.concatenate([angles, angles[:1] + 2 * np.pi])).max() if len(s) else 2 * np.pi
    if gap > np.pi / 2 and band < 0.05:  # the slice caught part of a ring only (stretched limbs
        return _tape(v, p, n, band * 2)  # space their vertex rings further apart): widen it
    if len(s) < 8:
        return 0.0
    return float(ConvexHull(pts).area)  # 2D: "area" is the perimeter


def _raw_measure(pheno) -> Dict[str, float]:
    """Tailor's measurements of a body in its rest pose: girths and lengths
    in m, mass in kg (Anny's volume x 980, uncalibrated)."""
    import anny
    import torch
    m = model()
    with torch.no_grad():
        out = m(**kwargs(pheno))
    v, heads = out["rest_vertices"][0].numpy(), out["rest_bone_heads"][0].numpy()
    J = lambda b: heads[bone(b)]
    seg = _segment_of()
    part = lambda *names: v[np.isin(seg, names)]
    res = {"height": float(v[:, 2].max() - v[:, 2].min()),
           "mass": float(anny.Anthropometry(m).mass(out["rest_vertices"])[0])}
    torso, up = part("torso"), np.array([0.0, 0, 1])
    z_hip = (J("upperleg01.L")[2] + J("upperleg01.R")[2]) / 2
    z_arm = (J("upperarm01.L")[2] + J("upperarm01.R")[2]) / 2
    span = z_arm - z_hip
    girth = lambda pts, z: _tape(pts, np.array([0, 0, z]), up)
    profile = lambda pts, lo, hi: [(z, girth(pts, z)) for z in np.linspace(lo, hi, 16)]
    z_chest, res["chest"] = max(profile(torso, z_arm - 0.30 * span, z_arm - 0.08 * span), key=lambda t: t[1])
    res["underbust"] = min(g for _, g in profile(torso, z_chest - 0.16 * span, z_chest - 0.06 * span))
    z_waist, res["waist"] = min(profile(torso, z_hip + 0.30 * span, z_chest - 0.12 * span), key=lambda t: t[1])
    res["belly"] = max(g for _, g in profile(torso, z_hip + 0.12 * span, z_waist))
    res["hips"] = max(g for _, g in profile(part("torso", "upperleg.L", "upperleg.R"), z_hip - 0.12 * span, z_hip + 0.04 * span))
    def round_axis(p, n, r, skip):
        """Girth of whatever lies within `r` of the axis through p along n,
        except the body parts in `skip` (the other limb, the torso next to
        an arm): skinning alone missed the throat (head bones) and the
        wrist (hand bones)."""
        n = n / np.linalg.norm(n)
        d = v - p
        near = np.linalg.norm(d - np.outer(d @ n, n), axis=1) < r
        return _tape(v[near & ~np.isin(seg, skip)], p, n)

    neck_axis = J("head") - J("neck01")
    res["neck"] = round_axis(J("neck01") + 0.4 * neck_axis, neck_axis, 0.09,
                             ["upperarm.L", "upperarm.R", "lowerarm.L", "lowerarm.R"])

    def limb(a, b, t, r):  # girth across the bone a -> b at fraction t (both sides averaged)
        g = []
        for s, o in (("L", "R"), ("R", "L")):
            axis = J(f"{b}.{s}") - J(f"{a}.{s}")
            skip = ["torso", "neck"] + [f"{k}.{o}" for k in ("upperarm", "lowerarm", "upperleg", "lowerleg")]
            if a.startswith("upperleg") or a.startswith("lowerleg"):
                skip.remove("torso")  # the thigh's top is skinned to the pelvis
            g.append(round_axis(J(f"{a}.{s}") + t * axis, axis, r, skip))
        return float(np.mean(g))

    res["upper_arm"] = limb("upperarm01", "lowerarm01", 0.5, 0.09)
    res["forearm"] = limb("lowerarm01", "wrist", 0.25, 0.07)
    res["wrist"] = limb("lowerarm01", "wrist", 0.97, 0.05)
    res["thigh"] = limb("upperleg01", "lowerleg01", 0.2, 0.14)
    res["calf"] = limb("lowerleg01", "foot", 0.3, 0.09)
    # tailors measure from the shoulder point (acromion), outside the joint:
    # joint to joint scaled to a tailor's average (35 -> 46, 50.5 -> 59 cm)
    res["shoulder_width"] = SHOULDER_K * float(np.linalg.norm(J("upperarm01.L") - J("upperarm01.R")))
    res["arm_length"] = ARM_K * float(np.mean([np.linalg.norm(J(f"lowerarm01.{s}") - J(f"upperarm01.{s}"))
                                               + np.linalg.norm(J(f"wrist.{s}") - J(f"lowerarm01.{s}")) for s in "LR"]))
    mid = v[(np.abs(v[:, 0]) < 0.01) & (v[:, 2] < z_hip) & (v[:, 2] > J("lowerleg01.L")[2])]
    res["inseam"] = float(mid[:, 2].min() - v[:, 2].min()) if len(mid) else 0.0
    return res


@lru_cache(maxsize=2)
def _mass_scale(gender: float) -> float:
    """Anny's volume x 980 kg/m3 is light (its average body has BMI ~20 for
    men, ~18 for women), which put normal weights at the slider's top:
    scale it so the average body weighs AVERAGE_BMI."""
    avg = _raw_measure({k: 0.5 for k in model().phenotype_labels} | {"gender": gender})
    return AVERAGE_BMI * avg["height"] ** 2 / avg["mass"]


def measure(pheno) -> Dict[str, float]:
    """`_raw_measure` with the mass calibrated (kg); everything else in m."""
    raw = _raw_measure(pheno)
    return raw | {"mass": raw["mass"] * _mass_scale(pheno["gender"])}


def measurements_cm(pheno) -> Dict[str, float]:
    """What the user sees (and the Body doc keeps): cm, rounded; mass in kg."""
    got = measure(pheno)
    return {k: round(v, 1) if k == "mass" else round(v * 100, 1) for k, v in got.items()}


def fit_phenotype(gender: str, height_cm: float, weight_kg: float, **girths_cm: Optional[float]) -> Dict[str, float]:
    """The shape closest to the measurements (`girths_cm`: any of LOCAL's
    keys + "_cm", e.g. waist_cm, upper_arm_cm). Two stages:
    1. Anny's global phenotype (height, weight extrapolated to WEIGHT_MAX,
       muscle, proportions) on height, weight, chest, waist and hips; height
       weighted tight (2 mm: at 1 cm the fit traded it for girth).
    2. Each given measurement's local modifier on what's left: damped
       Gauss-Newton, backtracking, bounded (scipy's least_squares made no
       progress within a budget of evaluations). 5-40 s."""
    from scipy.optimize import least_squares
    asked = {k[:-3]: v for k, v in girths_cm.items() if v and k[:-3] in LOCAL}
    base = {k: 0.5 for k in model().phenotype_labels} | {"gender": GENDER[gender]}
    main = [("height", height_cm / 100, 0.002), ("mass", weight_kg, 1.0)]
    main += [(k, asked[k] / 100, 0.02) for k in ("chest", "waist", "hips") if k in asked]

    def stage1(x):
        got = measure(base | dict(zip(FIT, x)))
        return [(got[k] - t) / s for k, t, s in main] + [(x[2] - 0.5) / 0.5, (x[3] - 0.5) / 0.5]

    hi = [1, WEIGHT_MAX, 1, 1]
    x = least_squares(stage1, [0.5] * len(FIT), bounds=([0] * 4, hi), diff_step=0.02, max_nfev=60).x
    pheno = base | {k: round(float(v), 4) for k, v in zip(FIT, x)}
    if not asked:
        return pheno

    names = [k for k in LOCAL if k in asked]
    # height was fitted in stage 1; at 2 mm scale here any modifier's side
    # effect on it (a neck, a shoulder) blocked every step
    targets = [(k, asked[k] / 100, 0.01) for k in names]

    def apply(y):
        out = dict(pheno)
        for k, val in zip(names, y):
            for label in LOCAL[k]:
                out[label] = float(val)
        return out

    def resid(y):
        got = measure(apply(y))
        return np.array([(got[k] - t) / s for k, t, s in targets])

    up = np.array([UPPER.get(k, 3.0) for k in names])  # MakeHuman's -1..1, extrapolated
    # Damped Gauss-Newton with the Jacobian measured afresh every round (n+1
    # evaluations, ~0.3 s each): Broyden's estimate went stale and stalled
    # 5-10 cm short, per-measurement steps ignored that waist, belly and
    # hips (or forearm and wrist) move each other and diverged.
    n = len(names)
    eye = np.eye(n)
    y = np.zeros(n)
    r = resid(y)
    for _ in range(8):
        if np.abs(r).max() < 0.5:  # within 5 mm everywhere
            break
        h = np.where(y + 0.25 > up, -0.25, 0.25)  # step inwards at the upper bound
        J = np.stack([(resid(y + h[i] * eye[i]) - r) / h[i] for i in range(n)], axis=1)
        step = np.linalg.solve(J.T @ J + 1.0 * eye, -J.T @ r)  # damped: wrist/forearm are near collinear
        for _ in range(4):
            y_new = np.clip(y + step, -2.0, up)
            r_new = resid(y_new)
            if np.linalg.norm(r_new) < np.linalg.norm(r):
                break
            step /= 2
        else:
            break
        y, r = y_new, r_new
    return {k: round(v, 4) for k, v in apply(y).items()}


def fit_notes(pheno: Dict[str, float], height_cm: float, weight_kg: float, **girths_cm: Optional[float]) -> list:
    """What the fitted body couldn't match, in words for the user."""
    got = measure(pheno)
    notes = []
    for key, want in girths_cm.items():
        k = key[:-3]
        if want and k in LOCAL and abs(got[k] * 100 - want) > 3:
            notes.append(f"{k.replace('_', ' ').capitalize()}: asked {want:.0f} cm, closest {got[k] * 100:.0f} cm.")
    # with any tape measurement the shape wins (density varies, and a limb
    # modifier moves the mass too); height + weight alone must hit the weight
    if not any(girths_cm.values()) and abs(got["mass"] - weight_kg) > 5:
        light = got["mass"] > weight_kg
        notes.append(f"{weight_kg:.0f} kg is {'light' if light else 'heavy'} for these measurements: "
                     f"the closest body weighs about {got['mass']:.0f} kg. Check your weight.")
    if abs(got["height"] * 100 - height_cm) > 2:
        notes.append(f"Height: asked {height_cm:.0f} cm, closest {got['height'] * 100:.0f} cm.")
    return notes
