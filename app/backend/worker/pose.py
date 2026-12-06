"""Body joints on a photo (plan 16a): RTMPose-m (OpenMMLab, Apache-2.0
code; weights trained on public pose datasets incl. research-only ones, see
app/backend/CLAUDE.md) as ONNX on the onnxruntime rembg already brings. No
person detector: the caller passes the person's box (from the matte).
COCO-17 joints; we keep the ones body_measure uses.

Model baked into the worker image (Dockerfile), path in POSE_MODEL.
"""
import os
from functools import lru_cache
from typing import Dict, Tuple

import numpy as np
from PIL import Image

W, H = 192, 256  # the model's input
MEAN = np.array([123.675, 116.28, 103.53], np.float32)
STD = np.array([58.395, 57.12, 57.375], np.float32)
JOINTS = {"shoulder_l": 5, "shoulder_r": 6, "elbow_l": 7, "elbow_r": 8, "wrist_l": 9, "wrist_r": 10,
          "hip_l": 11, "hip_r": 12, "knee_l": 13, "knee_r": 14, "ankle_l": 15, "ankle_r": 16}


@lru_cache(maxsize=1)
def _session():
    import onnxruntime as ort
    return ort.InferenceSession(os.getenv("POSE_MODEL", "/models/rtmpose/rtmpose-m.onnx"),
                                providers=["CPUExecutionProvider"])


def joints(image: Image.Image, box: Tuple[float, float, float, float]) -> Dict[str, Tuple[float, float, float]]:
    """{name: (x, y, score)} in the image's pixels; `_l` = the person's left
    (the image's right on a front photo). `box` = (x0, y0, x1, y1) of the person."""
    x0, y0, x1, y1 = box
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    w, h = (x1 - x0) * 1.25, (y1 - y0) * 1.25  # the model's padding
    w, h = max(w, h * W / H), max(h, w * H / W)  # its aspect ratio
    extent = (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
    crop = image.convert("RGB").transform((W, H), Image.EXTENT, extent, Image.BILINEAR)
    x = ((np.asarray(crop, np.float32) - MEAN) / STD).transpose(2, 0, 1)[None]
    simcc_x, simcc_y = _session().run(None, {_session().get_inputs()[0].name: x})
    px, py = simcc_x[0].argmax(1) / 2.0, simcc_y[0].argmax(1) / 2.0  # split ratio 2
    score = np.minimum(simcc_x[0].max(1), simcc_y[0].max(1))
    return {name: (extent[0] + px[i] / W * w, extent[1] + py[i] / H * h, float(score[i]))
            for name, i in JOINTS.items()}
