# Copyright (c) 2026, Adel Noureddine.
# All rights reserved. This program and the accompanying materials
# are made available under the terms of the
# GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
# which accompanies this distribution, and is available at:
# https://www.gnu.org/licenses/lgpl-3.0.en.html
#
# Author : Adel Noureddine

"""The bundled sentence-embedding model, run with numpy alone.

all-MiniLM-L6-v2 is a 6-layer BERT encoder. Its weights ship inside the package
as int8 with one scale per row (see tools/build_model.py), so local mode works
offline right after ``pip install`` and needs neither PyTorch nor onnxruntime.
Output matches the reference sentence-transformers implementation.
"""

import json
import math
import threading
from importlib import resources

import numpy as np
from safetensors.numpy import load_file
from tokenizers import Tokenizer

MAX_TOKENS = 128
_BATCH = 16


def _erf(x: np.ndarray) -> np.ndarray:
    # Abramowitz & Stegun 7.1.26 (max abs error 1.5e-7); numpy has no vectorised erf.
    # Written with in-place operations: these arrays are large temporaries.
    a = np.abs(x)
    t = a * 0.3275911
    t += 1.0
    np.reciprocal(t, out=t)
    poly = t * 1.061405429
    for c in (-1.453152027, 1.421413741, -0.284496736, 0.254829592):
        poly += c
        poly *= t
    np.square(a, out=a)
    np.negative(a, out=a)
    np.exp(a, out=a)  # exp(-x²)
    poly *= a
    np.subtract(1.0, poly, out=poly)
    poly *= np.sign(x)
    return poly


def _gelu(x: np.ndarray) -> np.ndarray:
    out = _erf(x * np.float32(1.0 / math.sqrt(2.0)))
    out += 1.0
    out *= x
    out *= 0.5
    return out


def _layer_norm(x: np.ndarray, gamma: np.ndarray, beta: np.ndarray, eps: np.float32) -> np.ndarray:
    mean = x.mean(-1, keepdims=True)
    var = ((x - mean) ** 2).mean(-1, keepdims=True)
    return (x - mean) / np.sqrt(var + eps) * gamma + beta


class MiniLMEncoder:
    """Turns texts into unit-length 384-dim vectors (mean pooling)."""

    def __init__(self):
        root = resources.files("appcategorizer") / "data" / "minilm"
        with resources.as_file(root / "model.safetensors") as path:
            raw = load_file(str(path))
        config = json.loads((root / "config.json").read_text(encoding="utf-8"))
        with resources.as_file(root / "tokenizer.json") as path:
            self._tokenizer = Tokenizer.from_file(str(path))
        self._tokenizer.enable_truncation(MAX_TOKENS)
        self._tokenizer.no_padding()

        def dense(key: str) -> np.ndarray:
            return raw[key].astype(np.float32) * raw[key + ".scale"][:, None]

        self.hidden = config["hidden_size"]
        self._heads = config["num_attention_heads"]
        self._eps = np.float32(config["layer_norm_eps"])

        # Word embeddings stay int8; rows are scaled when looked up.
        self._word = raw["embeddings.word_embeddings.weight"]
        self._word_scale = raw["embeddings.word_embeddings.weight.scale"]
        self._position = dense("embeddings.position_embeddings.weight")
        self._token_type = dense("embeddings.token_type_embeddings.weight")[0]
        self._embedding_norm = (raw["embeddings.LayerNorm.weight"], raw["embeddings.LayerNorm.bias"])

        self._layers = []
        for i in range(config["num_hidden_layers"]):
            p = f"encoder.layer.{i}."
            qkv = np.concatenate([dense(p + f"attention.self.{n}.weight") for n in ("query", "key", "value")]).T.copy()
            qkv_bias = np.concatenate([raw[p + f"attention.self.{n}.bias"] for n in ("query", "key", "value")])
            self._layers.append((
                qkv, qkv_bias,
                dense(p + "attention.output.dense.weight").T.copy(), raw[p + "attention.output.dense.bias"],
                raw[p + "attention.output.LayerNorm.weight"], raw[p + "attention.output.LayerNorm.bias"],
                dense(p + "intermediate.dense.weight").T.copy(), raw[p + "intermediate.dense.bias"],
                dense(p + "output.dense.weight").T.copy(), raw[p + "output.dense.bias"],
                raw[p + "output.LayerNorm.weight"], raw[p + "output.LayerNorm.bias"],
            ))

    def _forward(self, ids: np.ndarray, mask: np.ndarray) -> np.ndarray:
        batch, length = ids.shape
        head_dim = self.hidden // self._heads
        x = self._word[ids].astype(np.float32) * self._word_scale[ids][..., None]
        x = _layer_norm(x + self._position[:length][None] + self._token_type, *self._embedding_norm, self._eps)
        # The dense layers work on (tokens, hidden) 2-D arrays: numpy multiplies
        # those with one BLAS call, while (batch, length, hidden) @ W takes a
        # slow stacked path (5-7x slower).
        x = x.reshape(batch * length, self.hidden)
        bias = ((1.0 - mask) * np.float32(-1e9))[:, None, None, :]
        scale = np.float32(1.0 / math.sqrt(head_dim))
        for qkv_w, qkv_b, o_w, o_b, g1, b1, i_w, i_b, f_w, f_b, g2, b2 in self._layers:
            qkv = (x @ qkv_w + qkv_b).reshape(batch, length, 3, self._heads, head_dim).transpose(2, 0, 3, 1, 4)
            scores = (qkv[0] @ qkv[1].transpose(0, 1, 3, 2)) * scale + bias
            scores -= scores.max(-1, keepdims=True)
            probs = np.exp(scores)
            probs /= probs.sum(-1, keepdims=True)
            context = (probs @ qkv[2]).transpose(0, 2, 1, 3).reshape(batch * length, self.hidden)
            x = _layer_norm(context @ o_w + o_b + x, g1, b1, self._eps)
            x = _layer_norm(_gelu(x @ i_w + i_b) @ f_w + f_b + x, g2, b2, self._eps)
        return x.reshape(batch, length, self.hidden)

    def encode(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.hidden), np.float32)
        encodings = self._tokenizer.encode_batch(list(texts))
        order = sorted(range(len(encodings)), key=lambda i: len(encodings[i].ids))
        out = np.zeros((len(encodings), self.hidden), np.float32)
        for start in range(0, len(order), _BATCH):
            idx = order[start:start + _BATCH]
            length = max(len(encodings[i].ids) for i in idx)
            ids = np.zeros((len(idx), length), np.int64)
            mask = np.zeros((len(idx), length), np.float32)
            for row, i in enumerate(idx):
                n = len(encodings[i].ids)
                ids[row, :n] = encodings[i].ids
                mask[row, :n] = 1.0
            hidden = self._forward(ids, mask)
            out[idx] = (hidden * mask[..., None]).sum(1) / mask.sum(1, keepdims=True)
        return out / np.clip(np.linalg.norm(out, axis=1, keepdims=True), 1e-12, None)


_encoder: MiniLMEncoder | None = None
_lock = threading.Lock()


def get_encoder() -> MiniLMEncoder:
    """Load the model once per process (about 0.3 s)."""
    global _encoder
    with _lock:
        if _encoder is None:
            _encoder = MiniLMEncoder()
        return _encoder
