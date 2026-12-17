"""Embedding provider interface and caching implementation for Trace Recall Engine.

This module provides an abstraction for text embeddings (Gemini and Local),
model-isolated caching, dimension validation, and exception-based error handling.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
import hashlib
import json
import os
import sqlite3
import urllib.request
from typing import Any


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class EmbeddingProvider(ABC):
    """Abstract interface for embedding document and query texts."""

    @abstractmethod
    def embed_document(self, text: str) -> list[float]:
        """Generate embedding vector for a document text."""
        ...

    @abstractmethod
    def embed_query(self, text: str) -> list[float]:
        """Generate embedding vector for a query text."""
        ...

    @property
    @abstractmethod
    def model_id(self) -> str:
        """Return identifier of the embedding model."""
        ...

    @property
    @abstractmethod
    def dimension(self) -> int | None:
        """Return vector dimension if known, else None."""
        ...

    @property
    def config_hash(self) -> str:
        """Return identifier string representing configuration."""
        dim_str = str(self.dimension) if self.dimension is not None else "dynamic"
        return f"{self.__class__.__name__}:{self.model_id}:{dim_str}"


class GeminiEmbeddingProvider(EmbeddingProvider):
    """Gemini embedding provider using REST API or Google Client SDK."""

    def __init__(
        self,
        api_key: str | None = None,
        model_id: str = "gemini-embedding-001",
        dimension: int = 768,
        timeout_sec: float = 30.0,
    ) -> None:
        self._api_key = api_key or os.environ.get("GEMINI_API_KEY") or ""
        self._model_id = model_id
        self._dimension = dimension
        self.timeout_sec = timeout_sec

    @property
    def model_id(self) -> str:
        return self._model_id

    @property
    def dimension(self) -> int | None:
        return self._dimension

    def _embed(self, text: str, task_type: str) -> list[float]:
        if not text or not text.strip():
            raise ValueError("Cannot embed empty or blank text")
        if not self._api_key:
            raise RuntimeError("GEMINI_API_KEY environment variable or api_key parameter is required")

        # Strip prefix if full path passed
        model_name = self._model_id
        if not model_name.startswith("models/"):
            model_name = f"models/{model_name}"

        url = f"https://generativelanguage.googleapis.com/v1beta/{model_name}:embedContent?key={self._api_key}"
        payload = {
            "model": model_name,
            "content": {
                "parts": [{"text": text}]
            },
            "taskType": task_type,
        }
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(req, timeout=self.timeout_sec) as resp:
                result = json.loads(resp.read().decode("utf-8"))
                values = result.get("embedding", {}).get("values")
                if not values or not isinstance(values, list):
                    raise RuntimeError("Gemini response missing valid embedding values")
                vector = [float(v) for v in values]
                if self._dimension is not None and len(vector) != self._dimension:
                    raise ValueError(f"Embedding dimension mismatch: expected {self._dimension}, got {len(vector)}")
                return vector
        except Exception as ex:
            # Do NOT log API key
            raise RuntimeError(f"Gemini embedding request failed for model {self._model_id}: {ex}") from ex

    def embed_document(self, text: str) -> list[float]:
        return self._embed(text, "RETRIEVAL_DOCUMENT")

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text, "RETRIEVAL_QUERY")


class LocalEmbeddingProvider(EmbeddingProvider):
    """Local embedding provider supporting OpenAI-compatible /v1/embeddings."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8080/v1",
        model_id: str = "local-embedding",
        api_key: str = "sk-local",
        dimension: int | None = None,
        timeout_sec: float = 30.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._model_id = model_id
        self.api_key = api_key
        self._dimension = dimension
        self.timeout_sec = timeout_sec

    @property
    def model_id(self) -> str:
        return self._model_id

    @property
    def dimension(self) -> int | None:
        return self._dimension

    def _embed(self, text: str) -> list[float]:
        if not text or not text.strip():
            raise ValueError("Cannot embed empty or blank text")

        url = f"{self.base_url}/embeddings"
        payload = {
            "model": self._model_id,
            "input": text,
        }
        data = json.dumps(payload).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(req, timeout=self.timeout_sec) as resp:
                result = json.loads(resp.read().decode("utf-8"))
                data_list = result.get("data", [])
                if not data_list or not isinstance(data_list, list):
                    raise RuntimeError("Local embedding response missing data array")
                embedding = data_list[0].get("embedding")
                if not embedding or not isinstance(embedding, list):
                    raise RuntimeError("Local embedding response missing valid embedding vector")
                vector = [float(v) for v in embedding]
                if self._dimension is not None:
                    if len(vector) != self._dimension:
                        raise ValueError(f"Embedding dimension mismatch: expected {self._dimension}, got {len(vector)}")
                else:
                    self._dimension = len(vector)
                return vector
        except Exception as ex:
            raise RuntimeError(f"Local embedding request failed at {url}: {ex}") from ex

    def embed_document(self, text: str) -> list[float]:
        return self._embed(text)

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


class EmbeddingCache:
    """Model-isolated persistent embedding cache backed by SQLite or Memory."""

    def __init__(self, store_or_path: Any = None) -> None:
        if store_or_path is None or isinstance(store_or_path, str):
            db_path = store_or_path or ":memory:"
            self.conn = sqlite3.connect(db_path)
            self.conn.row_factory = sqlite3.Row
            self._external_conn = False
        elif hasattr(store_or_path, "conn"):
            self.conn = store_or_path.conn
            self._external_conn = True
        else:
            raise ValueError("store_or_path must be a file path, ':memory:', or a store object with .conn")

        self._init_schema()

    def _init_schema(self) -> None:
        cur = self.conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS embedding_cache (
                model_id TEXT NOT NULL,
                config_hash TEXT NOT NULL,
                input_type TEXT NOT NULL,
                text_hash TEXT NOT NULL,
                text TEXT NOT NULL,
                dimension INTEGER NOT NULL,
                vector_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (model_id, config_hash, input_type, text_hash)
            )
            """
        )
        if not self._external_conn:
            self.conn.commit()

    def get(
        self,
        model_id: str,
        config_hash: str,
        input_type: str,
        text: str,
        expected_dimension: int | None = None,
    ) -> list[float] | None:
        text_hash = _sha256(text)
        row = self.conn.execute(
            """
            SELECT vector_json, dimension
            FROM embedding_cache
            WHERE model_id = ? AND config_hash = ? AND input_type = ? AND text_hash = ?
            """,
            (model_id, config_hash, input_type, text_hash),
        ).fetchone()

        if row is None:
            return None

        dim = int(row["dimension"])
        if expected_dimension is not None and dim != expected_dimension:
            raise ValueError(
                f"Embedding dimension mismatch: cached dimension {dim} does not match expected {expected_dimension}"
            )

        try:
            vector = json.loads(row["vector_json"])
            if not isinstance(vector, list) or len(vector) != dim:
                raise ValueError("Corrupted embedding vector in cache")
            return [float(v) for v in vector]
        except Exception as ex:
            raise ValueError(f"Corrupted cache entry detected: {ex}") from ex

    def put(
        self,
        model_id: str,
        config_hash: str,
        input_type: str,
        text: str,
        vector: list[float],
        created_at: str = "",
    ) -> None:
        if not vector:
            raise ValueError("Cannot cache empty vector")
        text_hash = _sha256(text)
        dim = len(vector)
        vector_json = json.dumps(vector)
        cur = self.conn.cursor()
        cur.execute(
            """
            INSERT OR REPLACE INTO embedding_cache
            (model_id, config_hash, input_type, text_hash, text, dimension, vector_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (model_id, config_hash, input_type, text_hash, text, dim, vector_json, created_at),
        )
        if not self._external_conn:
            self.conn.commit()


class CachedEmbeddingProvider(EmbeddingProvider):
    """Wrapper that caches embedding calls using model & configuration key isolation."""

    def __init__(
        self,
        provider: EmbeddingProvider,
        cache: EmbeddingCache | Any = None,
    ) -> None:
        self.provider = provider
        if cache is None:
            self.cache = EmbeddingCache(":memory:")
        elif isinstance(cache, EmbeddingCache):
            self.cache = cache
        else:
            self.cache = EmbeddingCache(cache)

    @property
    def model_id(self) -> str:
        return self.provider.model_id

    @property
    def dimension(self) -> int | None:
        return self.provider.dimension

    @property
    def config_hash(self) -> str:
        return self.provider.config_hash

    def embed_document(self, text: str) -> list[float]:
        cached = self.cache.get(
            self.model_id,
            self.config_hash,
            "document",
            text,
            expected_dimension=self.dimension,
        )
        if cached is not None:
            return cached
        vec = self.provider.embed_document(text)
        self.cache.put(self.model_id, self.config_hash, "document", text, vec)
        return vec

    def embed_query(self, text: str) -> list[float]:
        cached = self.cache.get(
            self.model_id,
            self.config_hash,
            "query",
            text,
            expected_dimension=self.dimension,
        )
        if cached is not None:
            return cached
        vec = self.provider.embed_query(text)
        self.cache.put(self.model_id, self.config_hash, "query", text, vec)
        return vec
