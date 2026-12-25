"""Downloads Marqo FashionSigLIP's ONNX files (see vision.py) into a folder:
`python fetch_models.py <folder>`. Run by the Dockerfile; standard library only."""
import hashlib
import sys
import urllib.request
from pathlib import Path

BASE = "https://huggingface.co/Marqo/marqo-fashionSigLIP/resolve/c56244cc94f92419e8369fa71efdaf403b124ce8/"
FILES = {
    "onnx/vision_model_fp16.onnx": "a6d3e644416e543c62344c06f7dc8be5687633901a2931faccbe28688e30737e",
    "onnx/text_model.onnx": "c1d501b23bddf27ba828c037b0780e44fdf47ca4c0b925ef190ab5bcf7aaf6e6",
    "tokenizer.json": "5bc9b16db0e7adf5c9a2bd57f8f9c8e6ebdaabe75679cc956d007f78036d5b4a",
}

if __name__ == "__main__":
    folder = Path(sys.argv[1])
    folder.mkdir(parents=True, exist_ok=True)
    for name, sha in FILES.items():
        target, seen = folder / name.rsplit("/", 1)[-1], hashlib.sha256()
        with urllib.request.urlopen(BASE + name, timeout=120) as r, open(target, "wb") as f:
            while block := r.read(1 << 20):
                seen.update(block)
                f.write(block)
        if seen.hexdigest() != sha:
            raise SystemExit(f"{name}: unexpected content")
        print(f"{target} {target.stat().st_size / 1e6:.0f} MB")
