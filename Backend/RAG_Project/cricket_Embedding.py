"""Chunk the extracted scorecards and index them in a persistent Chroma DB.

The default text splitter uses periods as separators, 500-character chunks,
and 50-character overlap. A size guard splits unusually long text that has no
periods, so chunks stay within 500 characters. The source page number is saved
as chunk metadata.

Run a local split/count check without calling the embeddings API:
    uv run python Backend/RAG_Project/cricket_Embedding.py --dry-run

Create embeddings and the persistent vector store:
    uv run python Backend/RAG_Project/cricket_Embedding.py

The indexing run uses OpenAI's ``text-embedding-3-small`` model and requires
``OPENAI_API_KEY`` in the repository-root ``.env``. Embedding the complete
document sends its content to the OpenAI API and may incur usage charges.
"""

import argparse
import hashlib
import os
import re
import shutil
from collections.abc import Iterator
from pathlib import Path

from dotenv import load_dotenv
from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_openai import OpenAIEmbeddings
from langchain_text_splitters import (
    CharacterTextSplitter,
    RecursiveCharacterTextSplitter,
)


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SOURCE = (
    Path(__file__).parent
    / "data"
    / "Mens_International_Cricket_All_Available_Scorecards.md"
)
DEFAULT_PERSIST_DIRECTORY = Path(r"D:\Vector Store\Cricket_RAG_Project")
COLLECTION_NAME = "mens_international_cricket_scorecards"
EMBEDDING_MODEL = "text-embedding-3-small"
ADD_BATCH_SIZE = 128


class CricketEmbedding:
    """Split scorecards into chunks and store their embeddings in Chroma."""

    def __init__(
        self,
        source_path: Path = DEFAULT_SOURCE,
        persist_directory: Path = DEFAULT_PERSIST_DIRECTORY,
    ) -> None:
        self.source_path = Path(source_path).expanduser().resolve()
        self.persist_directory = Path(persist_directory).expanduser().resolve()
        self.char_splitter = CharacterTextSplitter(
            separator=".",
            chunk_size=500,
            chunk_overlap=50,
            keep_separator="end",
        )
        self.size_guard_splitter = RecursiveCharacterTextSplitter(
            chunk_size=500,
            chunk_overlap=0,
            separators=[".", " ", ""],
            keep_separator="end",
        )

    def _iter_page_chunks(self) -> Iterator[Document]:
        if not self.source_path.is_file():
            raise FileNotFoundError(f"Source Markdown file not found: {self.source_path}")

        page_number: int | None = None
        page_lines: list[str] = []
        page_heading = re.compile(r"^## Page (\d+)\s*$")

        def make_documents(number: int, text: str) -> list[Document]:
            documents: list[Document] = []
            for bounded_text in self.size_guard_splitter.split_text(text):
                documents.extend(
                    self.char_splitter.create_documents(
                        [bounded_text],
                        metadatas=[
                            {
                                "source": self.source_path.name,
                                "page": number,
                            }
                        ],
                    )
                )
            return documents

        with self.source_path.open(encoding="utf-8") as source_file:
            for line in source_file:
                match = page_heading.match(line.rstrip("\r\n"))
                if match:
                    if page_number is not None:
                        yield from make_documents(page_number, "".join(page_lines))
                    page_number = int(match.group(1))
                    page_lines = []
                elif page_number is not None:
                    page_lines.append(line)

        if page_number is not None:
            yield from make_documents(page_number, "".join(page_lines))

        if page_number is None:
            raise ValueError(
                f"No '## Page N' sections found in {self.source_path}."
            )

    def _prepare_store(self, overwrite: bool) -> Chroma:
        load_dotenv(PROJECT_ROOT / ".env")
        if not os.getenv("OPENAI_API_KEY"):
            raise RuntimeError(
                "Set OPENAI_API_KEY in the repository-root .env file "
                "before creating embeddings."
            )
        embeddings = OpenAIEmbeddings(model=EMBEDDING_MODEL)

        if self.persist_directory.exists():
            if not self.persist_directory.is_dir():
                raise NotADirectoryError(
                    f"Chroma destination is not a directory: {self.persist_directory}"
                )
            has_existing_data = any(self.persist_directory.iterdir())
            if has_existing_data and not overwrite:
                raise FileExistsError(
                    f"Chroma destination already contains data: "
                    f"{self.persist_directory}. Choose another path or pass "
                    "--overwrite to replace this vector store."
                )
            if has_existing_data:
                shutil.rmtree(self.persist_directory)

        self.persist_directory.mkdir(parents=True, exist_ok=True)
        return Chroma(
            collection_name=COLLECTION_NAME,
            persist_directory=str(self.persist_directory),
            embedding_function=embeddings,
        )

    def build(self, *, dry_run: bool = False, overwrite: bool = False) -> int:
        """Index all page chunks and return their count.

        ``dry_run`` counts chunks without creating embeddings or a vector store.
        Set ``overwrite`` only when intentionally replacing an existing store.
        """
        if not self.source_path.is_file():
            raise FileNotFoundError(f"Source Markdown file not found: {self.source_path}")
        if not dry_run and self.persist_directory.exists():
            if not self.persist_directory.is_dir():
                raise NotADirectoryError(
                    f"Chroma destination is not a directory: {self.persist_directory}"
                )
            if any(self.persist_directory.iterdir()) and not overwrite:
                raise FileExistsError(
                    f"Chroma destination already contains data: "
                    f"{self.persist_directory}. Choose another path or pass "
                    "--overwrite to replace this vector store."
                )

        if dry_run:
            chunk_count = sum(1 for _ in self._iter_page_chunks())
            if chunk_count == 0:
                raise ValueError(f"No chunks created from {self.source_path}.")
            return chunk_count

        vector_store = self._prepare_store(overwrite)
        batch: list[Document] = []
        batch_ids: list[str] = []
        total_chunks = 0

        def add_batch() -> None:
            nonlocal total_chunks
            if batch:
                vector_store.add_documents(batch, ids=batch_ids)
                total_chunks += len(batch)
                print(f"Indexed {total_chunks:,} chunks...")
                batch.clear()
                batch_ids.clear()

        for chunk_index, document in enumerate(self._iter_page_chunks()):
            document.metadata["chunk"] = chunk_index
            identity = (
                f"{self.source_path.name}:{document.metadata['page']}:"
                f"{chunk_index}:{document.page_content}"
            )
            batch.append(document)
            batch_ids.append(hashlib.sha256(identity.encode("utf-8")).hexdigest())
            if len(batch) >= ADD_BATCH_SIZE:
                add_batch()

        add_batch()
        if total_chunks == 0:
            raise ValueError(f"No chunks created from {self.source_path}.")

        print(f"Chroma collection: {COLLECTION_NAME}")
        print(f"Persistent vector store: {self.persist_directory}")
        return total_chunks


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Chunk the scorecards Markdown and create a Chroma vector store."
    )
    parser.add_argument(
        "--source",
        type=Path,
        default=DEFAULT_SOURCE,
        help=f"Input Markdown path (default: {DEFAULT_SOURCE}).",
    )
    parser.add_argument(
        "--persist-directory",
        type=Path,
        default=DEFAULT_PERSIST_DIRECTORY,
        help=f"Chroma directory (default: {DEFAULT_PERSIST_DIRECTORY}).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Count chunks without calling the embeddings API or creating Chroma.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Delete and rebuild an existing Chroma store at the selected directory.",
    )
    args = parser.parse_args()

    indexer = CricketEmbedding(
        source_path=args.source,
        persist_directory=args.persist_directory,
    )
    chunk_count = indexer.build(dry_run=args.dry_run, overwrite=args.overwrite)
    if args.dry_run:
        print(f"Dry run complete: {chunk_count:,} chunks would be indexed.")
    else:
        print(f"Indexing complete: {chunk_count:,} chunks stored.")


if __name__ == "__main__":
    main()
