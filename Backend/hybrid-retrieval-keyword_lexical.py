"""BM25 keyword search over the saved Cricinfo records Markdown file."""

import re
from pathlib import Path

from rank_bm25 import BM25Okapi


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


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
    return chunks


class KeywordLexicalSearch:
    """Rank Markdown chunks by lexical term relevance using BM25."""

    def __init__(self, document_path: Path | None = None) -> None:
        self.document_path = document_path or Path(__file__).with_name(
            "cricinfo-records.md"
        )
        self.chunks = _load_chunks(self.document_path)
        tokenized_chunks = [_tokenize(chunk) for chunk in self.chunks]
        self.index = BM25Okapi(tokenized_chunks)

    def search(self, query: str, top_k: int = 5) -> list[dict[str, str | float]]:
        """Return the highest-scoring chunks for exact keyword-oriented queries."""
        if not query.strip():
            raise ValueError("Query must not be empty.")
        if top_k < 1:
            raise ValueError("top_k must be at least 1.")

        scores = self.index.get_scores(_tokenize(query))
        ranked_indexes = sorted(
            range(len(scores)),
            key=lambda index: scores[index],
            reverse=True,
        )
        return [
            {"text": self.chunks[index], "score": float(scores[index])}
            for index in ranked_indexes[:top_k]
            if scores[index] > 0
        ]


if __name__ == "__main__":
    searcher = KeywordLexicalSearch()
    user_query = input("Search Cricinfo records by keywords: ")
    for result in searcher.search(user_query):
        print(f"\nBM25 score: {result['score']:.3f}\n{result['text']}")
