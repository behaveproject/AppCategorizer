# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

"""Build the 8-bit MiniLM model bundled with the package.

Downloads sentence-transformers/all-MiniLM-L6-v2 (Apache-2.0) at a pinned
revision from Hugging Face, or reads a local copy, quantises every 2-D weight
to int8 with one float32 scale per row, and writes the result to
src/appcategorizer/data/minilm/.

Usage:
    python tools/build_model.py              # download from Hugging Face
    python tools/build_model.py --from DIR   # use an existing local copy

Needs numpy and safetensors (both are package dependencies).
"""

import argparse
import hashlib
import json
import shutil
import tempfile
import urllib.request
from pathlib import Path

import numpy as np
from safetensors.numpy import load_file, save_file

REPO = "sentence-transformers/all-MiniLM-L6-v2"
REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
# SHA-256 of each file at REVISION. model.safetensors: its lfs.oid in
# https://huggingface.co/api/models/{REPO}/tree/{REVISION}; the other two are
# plain git files, hashed from copies whose git blob ids match that tree.
SHA256 = {
    "model.safetensors": "53aa51172d142c89d9012cce15ae4d6cc0ca6895895114379cacb4fab128d9db",
    "tokenizer.json": "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037",
    "config.json": "953f9c0d463486b10a6871cc2fd59f223b2c70184f49815e7efbcab5d8908b41",
}
FILES = tuple(SHA256)
OUT = Path(__file__).resolve().parents[1] / "src" / "appcategorizer" / "data" / "minilm"

ATTRIBUTION = f"""\
all-MiniLM-L6-v2 (8-bit)
========================

This directory holds an 8-bit quantised copy of
https://huggingface.co/{REPO} (revision {REVISION}),
by the sentence-transformers project, distributed under the Apache License 2.0
(see LICENSE in this directory).

Changes from the original: weight matrices are stored as int8 with one float32
scale per row; the pooler weights are removed. Built with tools/build_model.py.
"""


def download(dest: Path) -> None:
    for name in FILES:
        url = f"https://huggingface.co/{REPO}/resolve/{REVISION}/{name}"
        request = urllib.request.Request(url, headers={"User-Agent": "appcategorizer-build"})
        digest = hashlib.sha256()
        with urllib.request.urlopen(request, timeout=120) as response, open(dest / name, "wb") as fh:
            while chunk := response.read(1 << 20):
                digest.update(chunk)
                fh.write(chunk)
        if digest.hexdigest() != SHA256[name]:
            (dest / name).unlink()
            raise SystemExit(
                f"error: SHA-256 mismatch for {name} downloaded from {url}\n"
                f"  expected {SHA256[name]}\n"
                f"  got      {digest.hexdigest()}\n"
                "Nothing was written to the bundled model."
            )
        print(f"downloaded {name} (SHA-256 verified)")


def quantize(weights: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    out: dict[str, np.ndarray] = {}
    for key, value in weights.items():
        key = key.removeprefix("bert.")
        if key.startswith("pooler.") or key.endswith("position_ids"):
            continue
        value = value.astype(np.float32)
        if value.ndim == 2:
            scale = np.abs(value).max(axis=1) / 127.0
            scale[scale == 0] = 1.0
            out[key] = np.round(value / scale[:, None]).astype(np.int8)
            out[key + ".scale"] = scale.astype(np.float32)
        else:
            out[key] = value
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--from", dest="source", type=Path, help="directory with an existing copy of the model files")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory() as tmp:
        source = args.source
        if source is None:
            source = Path(tmp)
            download(source)

        quantized = quantize(load_file(str(source / "model.safetensors")))
        OUT.mkdir(parents=True, exist_ok=True)
        save_file(quantized, str(OUT / "model.safetensors"), metadata={"source": f"{REPO}@{REVISION}", "format": "int8-rowwise"})

        config = json.loads((source / "config.json").read_text(encoding="utf-8"))
        keep = ("hidden_size", "num_attention_heads", "num_hidden_layers", "layer_norm_eps", "max_position_embeddings")
        (OUT / "config.json").write_text(json.dumps({k: config[k] for k in keep}, indent=2) + "\n", encoding="utf-8")
        shutil.copyfile(source / "tokenizer.json", OUT / "tokenizer.json")
        (OUT / "README.md").write_text(ATTRIBUTION, encoding="utf-8")

    size = sum(f.stat().st_size for f in OUT.iterdir()) / 1e6
    print(f"wrote {OUT} ({size:.1f} MB)")
    if not (OUT / "LICENSE").exists():
        print("note: add the Apache-2.0 license text as LICENSE in that directory")


if __name__ == "__main__":
    main()
