"""
Embeddings — turn text into vectors (lists of numbers that capture *meaning*).

This is the local, FREE, no-API half of our RAG pipeline. Two phrases that mean
the same thing (e.g. "built REST APIs" and "developed backend endpoints") get
vectors pointing in almost the same direction, so we can measure "how related
are these?" with simple math (cosine similarity) — no LLM, no cost, no limit.

We use `fastembed`: a small ONNX model (~90 MB) that runs on your CPU. The model
is downloaded once to a local cache, then loaded once per server run and reused.
"""
from __future__ import annotations

import numpy as np
from fastembed import TextEmbedding

# Small, fast, English model → 384-number vectors. Good balance for resume/JD text.
MODEL_NAME = "BAAI/bge-small-en-v1.5"
DIM = 384

# Loaded lazily so importing this file is instant; the model loads on first use.
_model: TextEmbedding | None = None


def _get_model() -> TextEmbedding:
    """Load the embedding model once (first call downloads ~90 MB, then cached)."""
    global _model
    if _model is None:
        _model = TextEmbedding(model_name=MODEL_NAME)
    return _model


def embed(texts: list[str]) -> np.ndarray:
    """
    Turn a list of texts into a matrix of UNIT vectors (one row per text).
    'Unit' = length 1, which makes cosine similarity just a dot product.
    Returns shape (len(texts), 384).
    """
    if not texts:
        return np.zeros((0, DIM), dtype=np.float32)
    vectors = np.array(list(_get_model().embed(texts)), dtype=np.float32)
    # L2-normalize each row so similarity lands in [-1, 1] and = dot product.
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return vectors / norms


def similarity(query_vec: np.ndarray, doc_vecs: np.ndarray) -> np.ndarray:
    """
    Cosine similarity of ONE query vector against MANY document vectors.
    Returns a 1-D array of scores (higher = more related). Assumes unit vectors.
    """
    if doc_vecs.shape[0] == 0:
        return np.zeros((0,), dtype=np.float32)
    return doc_vecs @ query_vec
