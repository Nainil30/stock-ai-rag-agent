"""Knowledge-base index (SPEC §12): dense vectors in Chroma + a bm25s keyword index, both
filterable by ticker and ``filed <= as_of``. Chunks themselves live in ``chunks.parquet``.

Embeddings: fastembed ``BAAI/bge-small-en-v1.5`` (local ONNX, free). ``HashEmbedder`` is a
deterministic offline stand-in used by CI and the demo when the model isn't downloaded.
"""

from __future__ import annotations

import hashlib
import itertools
import math
import re
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any, Protocol

import numpy as np
import pandas as pd

from stock_agent.knowledge.chunking import Chunk

TOKEN = re.compile(r"[a-z0-9]+")
STOP = frozenset(
    [
        "the",
        "a",
        "an",
        "and",
        "or",
        "of",
        "to",
        "in",
        "for",
        "on",
        "with",
        "by",
        "as",
        "at",
        "from",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "this",
        "that",
        "these",
        "those",
        "it",
        "its",
        "our",
        "we",
        "us",
        "their",
        "they",
        "which",
    ]
)


def tokenize(text: str) -> list[str]:
    return [t for t in TOKEN.findall(text.lower()) if t not in STOP and len(t) > 1]


class Embedder(Protocol):
    name: str

    def embed(self, texts: Sequence[str]) -> np.ndarray: ...


class HashEmbedder:
    """Deterministic feature-hashing embedder (unigrams + bigrams, L2-normalised)."""

    def __init__(self, dim: int = 384) -> None:
        self.dim = dim
        self.name = f"hash-{dim}"

    def embed(self, texts: Sequence[str]) -> np.ndarray:
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for i, text in enumerate(texts):
            toks = tokenize(text)
            for feat in toks + [f"{a}_{b}" for a, b in itertools.pairwise(toks)]:
                h = int(hashlib.md5(feat.encode(), usedforsecurity=False).hexdigest()[:8], 16)
                out[i, h % self.dim] += 1.0 if (h >> 31) & 1 else -1.0
            n = np.linalg.norm(out[i])
            if n > 0:
                out[i] /= n
        return out


class FastEmbedder:
    def __init__(
        self, model: str = "BAAI/bge-small-en-v1.5", cache_dir: Path | None = None
    ) -> None:
        from fastembed import TextEmbedding  # noqa: PLC0415

        self.name = model
        self.model = TextEmbedding(
            model_name=model, cache_dir=str(cache_dir) if cache_dir else None
        )

    def embed(self, texts: Sequence[str]) -> np.ndarray:
        return np.array(list(self.model.embed(list(texts), batch_size=32)), dtype=np.float32)


class Reranker(Protocol):
    def score(self, query: str, texts: Sequence[str]) -> list[float]: ...


class FastReranker:
    def __init__(
        self, model: str = "Xenova/ms-marco-MiniLM-L-6-v2", cache_dir: Path | None = None
    ) -> None:
        from fastembed.rerank.cross_encoder import TextCrossEncoder  # noqa: PLC0415

        self.model = TextCrossEncoder(
            model_name=model, cache_dir=str(cache_dir) if cache_dir else None
        )

    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        return [float(s) for s in self.model.rerank(query, list(texts))]


class OverlapReranker:
    """Offline stand-in: query-term coverage × BM25-ish idf-free overlap."""

    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        q = set(tokenize(query))
        out = []
        for t in texts:
            toks = tokenize(t)
            hits = sum(1 for x in toks if x in q)
            cover = len(q & set(toks)) / max(1, len(q))
            out.append(cover + hits / max(1, math.sqrt(len(toks))))
        return out


def _filed_int(d: date) -> int:
    return d.year * 10000 + d.month * 100 + d.day


class KnowledgeIndex:
    def __init__(self, directory: Path | None, embedder: Embedder) -> None:
        import chromadb  # noqa: PLC0415

        self.dir = directory
        self.embedder = embedder
        if directory is None:
            self.client = chromadb.EphemeralClient()
        else:
            directory.mkdir(parents=True, exist_ok=True)
            self.client = chromadb.PersistentClient(path=str(directory / "chroma"))
        name = f"chunks_{re.sub(r'[^a-z0-9]', '_', embedder.name.lower())}"[:48]
        if directory is None:
            # Chroma's in-memory clients share one backend per process: isolate each index
            import uuid  # noqa: PLC0415

            name = f"{name}_{uuid.uuid4().hex[:10]}"
        self.collection = self.client.get_or_create_collection(
            name,
            metadata={"hnsw:space": "cosine"},
        )
        self.chunks = pd.DataFrame(columns=list(Chunk.__dataclass_fields__))
        self._bm25: Any = None
        self._bm25_ids: list[str] = []
        if directory is not None and (directory / "chunks.parquet").exists():
            self.chunks = pd.read_parquet(directory / "chunks.parquet")
            self._build_bm25()

    # ------------------------------------------------------------------ build
    def add(self, chunks: list[Chunk], batch: int = 256) -> int:
        new = [c for c in chunks if c.chunk_id not in set(self.chunks["chunk_id"])]
        if not new:
            return 0
        for i in range(0, len(new), batch):
            part = new[i : i + batch]
            vecs = self.embedder.embed([c.text for c in part])
            self.collection.upsert(
                ids=[c.chunk_id for c in part],
                embeddings=vecs.tolist(),
                metadatas=[
                    {
                        "ticker": c.ticker,
                        "filed": _filed_int(c.filed),
                        "form": c.form,
                        "section": c.section,
                    }
                    for c in part
                ],
            )
        frame = pd.DataFrame([c.to_row() for c in new])
        self.chunks = (
            frame if self.chunks.empty else pd.concat([self.chunks, frame], ignore_index=True)
        )
        if self.dir is not None:
            self.chunks.to_parquet(self.dir / "chunks.parquet", index=False)
        self._build_bm25()
        return len(new)

    def _build_bm25(self) -> None:
        import bm25s  # noqa: PLC0415

        if self.chunks.empty:
            self._bm25 = None
            return
        self._bm25_ids = list(self.chunks["chunk_id"])
        corpus = [tokenize(t) for t in self.chunks["text"]]
        retriever = bm25s.BM25()
        retriever.index(corpus, show_progress=False)
        self._bm25 = retriever
        self._row = {cid: i for i, cid in enumerate(self._bm25_ids)}

    # ------------------------------------------------------------------ search primitives
    def _mask(self, ticker: str | None, as_of: date) -> np.ndarray:
        filed = pd.to_datetime(self.chunks["filed"]).dt.date
        m = (filed <= as_of).to_numpy().copy()
        if ticker:
            m &= (self.chunks["ticker"] == ticker).to_numpy()
        return m

    def bm25(
        self, query: str, ticker: str | None, as_of: date, k: int = 30
    ) -> list[tuple[str, float]]:
        if self._bm25 is None:
            return []
        scores = np.asarray(self._bm25.get_scores(tokenize(query)), dtype=float)
        mask = self._mask(ticker, as_of)
        scores = np.where(mask, scores, -np.inf)
        top = np.argsort(-scores)[:k]
        return [
            (self._bm25_ids[i], float(scores[i]))
            for i in top
            if np.isfinite(scores[i]) and scores[i] > 0
        ]

    def dense(
        self, query: str, ticker: str | None, as_of: date, k: int = 30
    ) -> list[tuple[str, float]]:
        if self.chunks.empty:
            return []
        where: dict[str, Any] = {"filed": {"$lte": _filed_int(as_of)}}
        if ticker:
            where = {"$and": [{"ticker": ticker}, where]}
        n = int(self._mask(ticker, as_of).sum())
        if n == 0:
            return []
        res = self.collection.query(
            query_embeddings=self.embedder.embed([query]).tolist(), n_results=min(k, n), where=where
        )
        ids = res["ids"][0]
        dists = (res.get("distances") or [[0.0] * len(ids)])[0]
        known = set(self.chunks["chunk_id"])
        return [(i, 1.0 - float(d)) for i, d in zip(ids, dists, strict=True) if i in known]

    def get(self, chunk_ids: Sequence[str]) -> list[dict[str, Any]]:
        rows = self.chunks.set_index("chunk_id")
        out = []
        for cid in chunk_ids:
            if cid in rows.index:
                r = rows.loc[cid]
                out.append({"chunk_id": cid, **{k: r[k] for k in rows.columns}})
        return out


def load_in_memory(chunks_parquet: Path, embedder: Embedder) -> KnowledgeIndex:
    """Index a committed ``chunks.parquet`` in memory (demo, tests): no vector store on disk."""
    idx = KnowledgeIndex(None, embedder)
    df = pd.read_parquet(chunks_parquet)
    rows = []
    for r in df.to_dict("records"):
        r["filed"] = pd.Timestamp(r["filed"]).date()
        r["period_end"] = (
            None if pd.isna(r.get("period_end")) else pd.Timestamp(r["period_end"]).date()
        )
        rows.append(Chunk(**{k: r[k] for k in Chunk.__dataclass_fields__}))
    idx.add(rows)
    return idx
