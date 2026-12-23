"""Text embeddings for incident retrieval.

`hashing` is an offline lexical embedding: it matches shared words and word fragments, not meaning.
Vectors are stored with the embedder's name, and vectors from different embedders are never compared.
"""

from __future__ import annotations

import re

import httpx
from sklearn.feature_extraction.text import HashingVectorizer

DIMENSIONS = 512
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


class HashingEmbedder:
    name = "hashing-512-v1"

    def __init__(self):
        self._vectorizer = HashingVectorizer(n_features=DIMENSIONS, stop_words="english")

    def embed(self, text: str) -> list[float]:
        words = re.sub(r"[^A-Za-z0-9]+", " ", _CAMEL.sub(" ", text)).lower().split()
        stems = [re.sub(r"(ies|ing|ed|es|s|y)$", "", w) if len(w) > 4 else w for w in words]
        return self._vectorizer.transform([" ".join(stems)]).toarray()[0].tolist()


class OpenAIEmbedder:
    def __init__(self, api_key: str, model: str):
        self.name, self._model = f"openai:{model}:{DIMENSIONS}", model
        self._http = httpx.Client(
            base_url="https://api.openai.com/v1", timeout=30, headers={"Authorization": f"Bearer {api_key}"}
        )

    def embed(self, text: str) -> list[float]:
        payload = {"model": self._model, "input": text[:8000], "dimensions": DIMENSIONS}
        response = self._http.post("/embeddings", json=payload)
        response.raise_for_status()
        return response.json()["data"][0]["embedding"]
