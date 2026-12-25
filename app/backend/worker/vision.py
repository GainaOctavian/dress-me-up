"""Marqo FashionSigLIP (Apache-2.0): photos and texts in one space, trained on
fashion. Its ONNX files run on rembg's onnxruntime, so the worker needs no torch.

On 36 labelled photos it got the garment family right 35 times (ViT-B-32/laion2b
31) and the neckline 11 of 11 (9). The fp16 vision model runs as well as the full
one; the fp16 *text* model crashes onnxruntime on CPU, so that one is full size.
"""
import os
import re
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

MODEL = Path(os.getenv("FASHION_MODEL", "/models/fashion"))
CONTEXT, EOS = 64, 1  # tokens per text, padded with the end token as in training
SCALE = 100.0         # cosine -> logits, as in the model card


@lru_cache(maxsize=2)
def _session(name: str):
    import onnxruntime  # heavy import, load once
    return onnxruntime.InferenceSession(str(MODEL / name), providers=["CPUExecutionProvider"])


@lru_cache(maxsize=1)
def _tokenizer():
    from tokenizers import Tokenizer
    return Tokenizer.from_file(str(MODEL / "tokenizer.json"))


def _unit(a: np.ndarray) -> np.ndarray:
    return a / np.linalg.norm(a, axis=-1, keepdims=True)


def embed_texts(texts: list) -> np.ndarray:
    """(n, 768) unit vectors."""
    out = []
    for text in texts:
        plain = " ".join(re.sub(r"[^\w\s]", "", text.replace("_", " ")).lower().split())
        ids = _tokenizer().encode(plain, add_special_tokens=False).ids[:CONTEXT - 1]
        ids = np.array([ids + [EOS] * (CONTEXT - len(ids))], dtype=np.int64)
        out.append(_session("text_model.onnx").run(["text_embeds"], {"input_ids": ids})[0][0])
    return _unit(np.array(out, dtype=np.float32))


def embed_image(image: Image.Image) -> np.ndarray:
    """(768,) unit vector."""
    a = np.asarray(image.convert("RGB").resize((224, 224), Image.BICUBIC), dtype=np.float32) / 127.5 - 1
    return _unit(_session("vision_model_fp16.onnx").run(
        ["image_embeds"], {"pixel_values": a.transpose(2, 0, 1)[None]})[0][0].astype(np.float32))


def probabilities(image: np.ndarray, texts: np.ndarray) -> np.ndarray:
    """How well each text fits the image, against the others (softmax)."""
    s = SCALE * texts @ image
    e = np.exp(s - s.max())
    return e / e.sum()
