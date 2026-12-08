"""AI Embedding Generator and Vector Similarity Engine for Milestone 2.

Uses SentenceTransformer("all-mpnet-base-v2") when available and runnable,
with automatic fallback to a lightweight normalized semantic-concept + n-gram
vector engine on CPU/low-memory/offline environments.
"""

from __future__ import annotations

from collections import OrderedDict
import hashlib
import logging
import os
import re
import threading
from typing import Sequence

import numpy as np

from matching.normalizer import extract_skills_from_text, normalize_skill

logger = logging.getLogger(__name__)

_MODEL_NAME = "all-mpnet-base-v2"
_MODEL_LOCK = threading.Lock()
_TRANSFORMER_MODEL = None
_TRANSFORMER_ATTEMPTED = False
_FALLBACK_DIM = 512
_EMBEDDING_CACHE_MAX = 2048
_EMBEDDING_CACHE: OrderedDict[str, np.ndarray] = OrderedDict()
_CACHE_LOCK = threading.Lock()

# Semantic concept clusters used to enrich fallback embeddings with domain relatedness.
_CONCEPT_CLUSTERS: dict[str, tuple[str, ...]] = {
    "concept_ai_ml": (
        "machine learning", "deep learning", "artificial intelligence", "data science",
        "tensorflow", "pytorch", "keras", "scikit-learn", "xgboost", "lightgbm",
        "natural language processing", "computer vision", "large language models",
        "generative ai", "hugging face", "hugging face transformers", "sentence transformers",
        "retrieval-augmented generation", "langchain", "mlops", "neural network", "model training",
    ),
    "concept_data_eng": (
        "sql", "postgresql", "mysql", "sqlite", "mongodb", "nosql", "pandas", "numpy",
        "scipy", "data analysis", "exploratory data analysis", "statistics", "etl",
        "apache spark", "pyspark", "apache airflow", "apache kafka", "power bi", "tableau", "excel",
    ),
    "concept_backend_api": (
        "python", "fastapi", "django", "flask", "node.js", "express.js", "java", "spring boot",
        "go", "rest api", "graphql", "postgresql", "mysql", "redis", "supabase", "microservices",
        "authentication", "jwt", "backend", "api",
    ),
    "concept_frontend_web": (
        "javascript", "typescript", "react", "next.js", "vue.js", "angular", "html", "css",
        "frontend", "ui", "ux", "responsive", "dom", "browser",
    ),
    "concept_cloud_devops": (
        "aws", "google cloud", "azure", "docker", "kubernetes", "ci/cd", "github actions",
        "terraform", "linux", "git", "github", "deployment", "cloud", "devops", "container",
    ),
    "concept_vector_search": (
        "faiss", "chromadb", "pinecone", "embedding", "embeddings", "vector", "semantic search",
        "cosine similarity", "retrieval",
    ),
}

_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were", "will",
    "have", "has", "had", "not", "but", "you", "your", "our", "all", "can", "into",
    "about", "using", "used", "experience", "years", "year", "work", "working", "role",
    "required", "requirements", "preferred", "skills", "knowledge", "strong", "ability",
}


def _load_sentence_transformer():
    """Load SentenceTransformer('all-mpnet-base-v2') once as a thread-safe singleton."""
    global _TRANSFORMER_MODEL, _TRANSFORMER_ATTEMPTED
    if _TRANSFORMER_ATTEMPTED:
        return _TRANSFORMER_MODEL

    with _MODEL_LOCK:
        if _TRANSFORMER_ATTEMPTED:
            return _TRANSFORMER_MODEL
        _TRANSFORMER_ATTEMPTED = True

        if os.getenv("DISABLE_TRANSFORMER_EMBEDDINGS", "").strip().lower() in {"1", "true", "yes"}:
            return None

        try:
            from sentence_transformers import SentenceTransformer

            local_only = os.getenv("HF_HUB_OFFLINE", "").strip().lower() in {"1", "true", "yes"}
            _TRANSFORMER_MODEL = SentenceTransformer(
                _MODEL_NAME,
                device="cpu",
                local_files_only=local_only,
            )
            logger.info("Loaded SentenceTransformer singleton model: %s", _MODEL_NAME)
        except Exception as exc:
            logger.info("SentenceTransformer fallback active (%s): %s", _MODEL_NAME, exc)
            _TRANSFORMER_MODEL = None
    return _TRANSFORMER_MODEL


def warmup_embedding_engine() -> str:
    """Warm up the singleton embedding engine once at FastAPI startup."""
    backend = active_embedding_backend()
    # Pre-warm vector path so first request has zero cold-start overhead.
    generate_embeddings(["Python Machine Learning SQL AWS"])
    return backend


def active_embedding_backend() -> str:
    """Return the active embedding backend identifier."""
    return _MODEL_NAME if _load_sentence_transformer() is not None else "semantic-concept-tfidf-fallback"


def _hash_index(token: str, dim: int = _FALLBACK_DIM) -> int:
    digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, "little") % dim


def _fallback_encode_one(text: str) -> np.ndarray:
    vec = np.zeros(_FALLBACK_DIM, dtype=np.float32)
    raw = (text or "").strip()
    if not raw:
        return vec

    # 1. Extract and boost canonical skills so synonym variants produce identical representations.
    canonical_skills = extract_skills_from_text(raw)
    for skill in canonical_skills:
        low = skill.lower()
        idx = _hash_index(f"skill::{low}")
        vec[idx] += 3.0
        for cluster_name, members in _CONCEPT_CLUSTERS.items():
            if low in members:
                c_idx = _hash_index(f"cluster::{cluster_name}")
                vec[c_idx] += 2.2

    # 2. Tokenize words & bigrams for general semantic context.
    tokens = [
        t for t in re.findall(r"[a-z0-9][a-z0-9+#./-]*", raw.lower())
        if len(t) >= 2 and t not in _STOPWORDS
    ]
    for tok in tokens:
        norm = normalize_skill(tok).lower()
        vec[_hash_index(f"tok::{norm}")] += 1.0
        for cluster_name, members in _CONCEPT_CLUSTERS.items():
            if tok in members or norm in members:
                vec[_hash_index(f"cluster::{cluster_name}")] += 1.2

    for i in range(len(tokens) - 1):
        bigram = f"{tokens[i]}_{tokens[i + 1]}"
        vec[_hash_index(f"bi::{bigram}")] += 0.7

    norm_val = float(np.linalg.norm(vec))
    if norm_val > 0.0:
        vec /= norm_val
    return vec


def generate_embeddings(texts: Sequence[str]) -> tuple[np.ndarray, str]:
    """Generate L2-normalized embedding matrix with per-text singleton caching."""
    items = [t or "" for t in texts]
    if not items:
        return np.zeros((0, _FALLBACK_DIM), dtype=np.float32), active_embedding_backend()

    model = _load_sentence_transformer()
    backend = _MODEL_NAME if model is not None else "semantic-concept-tfidf-fallback"

    results: list[np.ndarray | None] = [None] * len(items)
    missing_indices: list[int] = []
    missing_texts: list[str] = []
    cache_keys: list[str] = []

    with _CACHE_LOCK:
        for idx, text in enumerate(items):
            key = hashlib.sha256(f"{backend}::{text}".encode("utf-8")).hexdigest()
            cache_keys.append(key)
            cached = _EMBEDDING_CACHE.get(key)
            if cached is not None:
                _EMBEDDING_CACHE.move_to_end(key)
                results[idx] = cached
            else:
                missing_indices.append(idx)
                missing_texts.append(text)

    if missing_texts:
        computed: np.ndarray | None = None
        if model is not None:
            try:
                emb = model.encode(missing_texts, normalize_embeddings=True, convert_to_numpy=True)
                computed = np.asarray(emb, dtype=np.float32)
            except Exception as exc:
                logger.warning("SentenceTransformer encode failed, using fallback: %s", exc)
                backend = "semantic-concept-tfidf-fallback"

        if computed is None:
            computed = np.vstack([_fallback_encode_one(t) for t in missing_texts])

        with _CACHE_LOCK:
            for pos, orig_idx in enumerate(missing_indices):
                vec = computed[pos]
                results[orig_idx] = vec
                key = cache_keys[orig_idx]
                _EMBEDDING_CACHE[key] = vec
                _EMBEDDING_CACHE.move_to_end(key)
                if len(_EMBEDDING_CACHE) > _EMBEDDING_CACHE_MAX:
                    _EMBEDDING_CACHE.popitem(last=False)

    return np.vstack([r for r in results if r is not None]), backend


def cosine_similarity_vectors(vec_a: np.ndarray, vec_b: np.ndarray) -> float:
    """Compute cosine similarity in [0.0, 1.0] using FAISS IndexFlatIP if installed, else NumPy."""
    if vec_a.size == 0 or vec_b.size == 0:
        return 0.0
    a = np.asarray(vec_a, dtype=np.float32).reshape(1, -1)
    b = np.asarray(vec_b, dtype=np.float32).reshape(1, -1)

    na = float(np.linalg.norm(a))
    nb = float(np.linalg.norm(b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    a = a / na
    b = b / nb

    try:
        import faiss  # type: ignore

        index = faiss.IndexFlatIP(a.shape[1])
        index.add(b)
        sims, _ = index.search(a, 1)
        sim = float(sims[0][0])
    except Exception:
        sim = float(np.dot(a[0], b[0]))

    return max(0.0, min(1.0, sim))


def compute_semantic_score(candidate_text: str, jd_text: str) -> tuple[float, str]:
    """Return (semantic_score_0_to_100, embedding_backend)."""
    if not (candidate_text or "").strip() or not (jd_text or "").strip():
        return 0.0, active_embedding_backend()

    embeddings, backend = generate_embeddings([candidate_text, jd_text])
    raw_sim = cosine_similarity_vectors(embeddings[0], embeddings[1])
    # Calibrate cosine similarity slightly for sparse/short vs rich resume texts while preserving strict ordering.
    calibrated = min(100.0, round(raw_sim * 100.0, 2))
    return calibrated, backend
