"""Semantic vector search over the saved Cricinfo records Markdown file."""

import re
from pathlib import Path
from typing import Sequence

from dotenv import load_dotenv
from openai import OpenAI


def _load_chunks(path: Path, max_chars: int = 1400) -> list[str]:
    chunks: list[str] = []
    current: list[str] = []
    current_length = 0

    def save_chunk() -> None:
        nonlocal current, current_length
        chunk = "\n".join(current).strip()
        if chunk:
            chunks.append(chunk)
        current = []
        current_length = 0

    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("#") and current:
            save_chunk()
        if current and current_length + len(line) > max_chars:
            save_chunk()
        current.append(line)
        current_length += len(line) + 1

    save_chunk()
    if not chunks:
        raise ValueError(f"No searchable text found in {path}.")

    return [
        re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", chunk)
        for chunk in chunks
    ]


def _cosine_similarity(left: Sequence[float], right: Sequence[float]) -> float:
    dot_product = sum(a * b for a, b in zip(left, right))
    left_norm = sum(value * value for value in left) ** 0.5
    right_norm = sum(value * value for value in right) ** 0.5
    if not left_norm or not right_norm:
        return 0.0
    return dot_product / (left_norm * right_norm)


class VectorSemanticSearch:
    """Rank Markdown chunks by meaning using OpenAI text embeddings."""

    def __init__(
        self,
        document_path: Path | None = None,
        model: str = "text-embedding-3-small",
        client: OpenAI | None = None,
    ) -> None:
        project_root = Path(__file__).resolve().parents[1]
        load_dotenv(project_root / ".env")

        self.document_path = document_path or Path(__file__).with_name(
            "cricinfo-records.md"
        )
        self.model = model
        self.client = client or OpenAI()
        self.chunks = _load_chunks(self.document_path)
        self._chunk_embeddings: list[list[float]] | None = None

    def _embed(self, texts: list[str]) -> list[list[float]]:
        response = self.client.embeddings.create(
            model=self.model,
            input=texts,
            encoding_format="float",
        )
        return [item.embedding for item in response.data]

    def search(self, query: str, top_k: int = 5) -> list[dict[str, str | float]]:
        """Return semantically similar chunks; first search embeds the document."""
        if not query.strip():
            raise ValueError("Query must not be empty.")
        if top_k < 1:
            raise ValueError("top_k must be at least 1.")

        if self._chunk_embeddings is None:
            self._chunk_embeddings = self._embed(self.chunks)
        query_embedding = self._embed([query])[0]
        scored_chunks = [
            (
                _cosine_similarity(query_embedding, chunk_embedding),
                chunk,
            )
            for chunk, chunk_embedding in zip(self.chunks, self._chunk_embeddings)
        ]
        scored_chunks.sort(key=lambda result: result[0], reverse=True)
        return [
            {"text": chunk, "score": score}
            for score, chunk in scored_chunks[:top_k]
        ]


if __name__ == "__main__":
    searcher = VectorSemanticSearch()
    user_query = input("Search Cricinfo records by meaning: ")
    for result in searcher.search(user_query):
        print(f"\nCosine similarity: {result['score']:.3f}\n{result['text']}")
