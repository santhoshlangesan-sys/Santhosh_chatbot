import asyncio
import json
import os
import re
from pathlib import Path
from threading import Lock
from typing import TypedDict

import mysql.connector
from dotenv import load_dotenv
from fastmcp import FastMCP
from langchain_chroma import Chroma
from langchain_openai import OpenAIEmbeddings
from rank_bm25 import BM25Okapi


class ScorecardDocument(TypedDict):
    pages: list[int]
    title: str
    text: str


load_dotenv(Path(__file__).resolve().parents[1] / ".env")
mcp = FastMCP("Jaguars Database")
CRICINFO_RECORDS_PATH = Path(__file__).with_name("cricinfo-records.md")
MOST_RUNS_ODI_PATH = Path(__file__).with_name("Most-ODI-Runs.md")
INTERNATIONAL_SCORECARDS_PATH = (
    Path(__file__).parent
    / "RAG_Project"
    / "data"
    / "Mens_International_Cricket_All_Available_Scorecards.md"
)
CHROMA_PERSIST_DIRECTORY = Path(
    os.getenv("CRICKET_CHROMA_PATH", r"D:\Vector Store\Cricket_RAG_Project")
)
CHROMA_HOST = os.getenv("CRICKET_CHROMA_HOST")
CHROMA_PORT = os.getenv("CRICKET_CHROMA_PORT", "8000")
_scorecard_documents: list[ScorecardDocument] | None = None
_scorecard_index: BM25Okapi | None = None
_scorecard_vector_store: Chroma | None = None
_scorecard_vector_store_lock = Lock()


def _tokenize_search_text(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.casefold())


def _load_scorecard_index() -> tuple[list[ScorecardDocument], BM25Okapi]:
    global _scorecard_documents, _scorecard_index

    if _scorecard_documents is not None and _scorecard_index is not None:
        return _scorecard_documents, _scorecard_index

    if not INTERNATIONAL_SCORECARDS_PATH.is_file():
        raise FileNotFoundError(
            "International scorecards file not found: "
            f"{INTERNATIONAL_SCORECARDS_PATH}. "
            "Run Backend/RAG_Project/pdf_Retrieval.py to create it."
        )

    content = INTERNATIONAL_SCORECARDS_PATH.read_text(encoding="utf-8")
    page_sections = re.split(r"(?m)^## Page (\d+)\s*$", content)
    documents: list[ScorecardDocument] = []

    for index in range(1, len(page_sections), 2):
        page_number = int(page_sections[index])
        page_text = page_sections[index + 1].strip()
        if not page_text:
            continue

        first_line = next(
            (line.strip() for line in page_text.splitlines() if line.strip()),
            "",
        )
        if "continued" in first_line.casefold() and documents:
            document = documents[-1]
            document["pages"].append(page_number)
            document["text"] = f"{document['text']}\n\n{page_text}"
            continue

        if not re.search(r"\|\s*Match\s+\d+", page_text, re.IGNORECASE):
            continue

        documents.append(
            {
                "pages": [page_number],
                "title": first_line,
                "text": page_text,
            }
        )

    if not documents:
        raise ValueError(
            "No match scorecards were found in "
            f"{INTERNATIONAL_SCORECARDS_PATH}."
        )

    index = BM25Okapi(
        [_tokenize_search_text(str(document["text"])) for document in documents]
    )
    _scorecard_documents = documents
    _scorecard_index = index
    return documents, index


def _get_scorecard_vector_store() -> Chroma:
    global _scorecard_vector_store

    if _scorecard_vector_store is not None:
        return _scorecard_vector_store

    with _scorecard_vector_store_lock:
        if _scorecard_vector_store is not None:
            return _scorecard_vector_store

        if CHROMA_HOST:
            try:
                chroma_port = int(CHROMA_PORT)
            except ValueError as error:
                raise ValueError("CRICKET_CHROMA_PORT must be an integer.") from error
            if not 1 <= chroma_port <= 65535:
                raise ValueError("CRICKET_CHROMA_PORT must be between 1 and 65535.")

            vector_store = Chroma(
                collection_name="mens_international_cricket_scorecards",
                host=CHROMA_HOST,
                port=chroma_port,
                embedding_function=OpenAIEmbeddings(
                    model="text-embedding-3-small"
                ),
            )
            collection_location = f"{CHROMA_HOST}:{chroma_port}"
        else:
            chroma_database = CHROMA_PERSIST_DIRECTORY / "chroma.sqlite3"
            if not chroma_database.is_file():
                raise FileNotFoundError(
                    f"Chroma database not found: {chroma_database}. "
                    "Set CRICKET_CHROMA_PATH to the directory containing the "
                    "persisted Cricket RAG vector store, or set "
                    "CRICKET_CHROMA_HOST to use a Chroma HTTP server."
                )

            vector_store = Chroma(
                collection_name="mens_international_cricket_scorecards",
                persist_directory=str(CHROMA_PERSIST_DIRECTORY),
                embedding_function=OpenAIEmbeddings(
                    model="text-embedding-3-small"
                ),
            )
            collection_location = str(CHROMA_PERSIST_DIRECTORY)

        if not vector_store.get(limit=1, include=[]).get("ids"):
            raise ValueError(
                "The Chroma collection "
                "'mens_international_cricket_scorecards' is empty or missing "
                f"from {collection_location}."
            )

        _scorecard_vector_store = vector_store
        return vector_store


def get_db_connection() -> mysql.connector.MySQLConnection:
    """Open and return a connection to the Jaguars MySQL database."""
    user = os.getenv("MYSQL_USER")
    password = os.getenv("MYSQL_PASSWORD")
    missing = [
        name
        for name, value in (("MYSQL_USER", user), ("MYSQL_PASSWORD", password))
        if not value
    ]
    if missing:
        raise ValueError(
            "Set the following environment variables to connect to MySQL: "
            + ", ".join(missing)
        )

    return mysql.connector.connect(
        host=os.getenv("MYSQL_HOST", "localhost"),
        port=int(os.getenv("MYSQL_PORT", "3306")),
        user=user,
        password=password,
        database="jaguars",
        connection_timeout=10,
    )


def _fetch_rows(
    query: str, parameters: tuple[str, ...] = ()
) -> list[dict[str, object]]:
    connection = get_db_connection()
    try:
        cursor = connection.cursor(dictionary=True)
        try:
            cursor.execute(query, parameters)
            return cursor.fetchall()
        finally:
            cursor.close()
    finally:
        connection.close()


@mcp.tool()
async def list_players() -> str:
    """List the full Jaguars squad with each player's profile and statistics.

    Use this tool when the user asks to see all players, the squad, or compare
    statistics across the team. Returns a JSON object with a player count and
    each player's profile.
    """
    players = await asyncio.to_thread(
        _fetch_rows, "SELECT * FROM jaguars_stats ORDER BY Name"
    )
    return json.dumps(
        {"count": len(players), "players": players},
        indent=2,
        default=str,
    )


@mcp.tool()
async def get_player_details(player_name: str) -> str:
    """Get one Jaguars player's profile and statistics by name.

    Use this tool when the user asks about a specific player. Provide the
    player's name in `player_name`. Returns the player's details as JSON, or
    a JSON error if no matching player exists.
    """
    normalized_name = player_name.strip()
    if not normalized_name:
        return json.dumps({"error": "player_name must not be empty."})

    players = await asyncio.to_thread(
        _fetch_rows,
        "SELECT * FROM jaguars_stats WHERE Name = %s LIMIT 1",
        (normalized_name,),
    )
    if not players:
        return json.dumps(
            {"error": f"No player found with name '{normalized_name}'."}
        )
    return json.dumps({"player": players[0]}, indent=2, default=str)


@mcp.tool()
async def get_cricinfo_records() -> str:
    """Read the saved ESPNcricinfo records page as Markdown.

    Use this tool when the user asks for cricket records from ESPNcricinfo.
    The returned content is the locally saved crawl, not live data.
    """
    if not CRICINFO_RECORDS_PATH.is_file():
        raise FileNotFoundError(
            f"ESPNcricinfo records file not found: {CRICINFO_RECORDS_PATH}. "
            "Run Backend/crawl_cricinfo_records.py to create it."
        )

    content = CRICINFO_RECORDS_PATH.read_text(encoding="utf-8")
    if not content.strip():
        raise ValueError(f"ESPNcricinfo records file is empty: {CRICINFO_RECORDS_PATH}")
    return content


@mcp.tool()
async def get_most_odi_runs() -> str:
    """Read the saved ESPNcricinfo most ODI runs table.

    Use this tool when the user asks who has the most ODI runs, asks for
    ODI run rankings, or requests a player's position in that list.
    The returned content is a saved snapshot, not live data.
    """
    if not MOST_RUNS_ODI_PATH.is_file():
        raise FileNotFoundError(
            f"Most ODI Runs file not found: {MOST_RUNS_ODI_PATH}."
        )

    content = MOST_RUNS_ODI_PATH.read_text(encoding="utf-8")
    if not content.strip():
        raise ValueError(f"Most ODI Runs file is empty: {MOST_RUNS_ODI_PATH}")
    return content


@mcp.tool()
async def search_international_scorecards(query: str, limit: int = 5) -> str:
    """Search scorecards with BM25 keywords and Chroma vector similarity.

    Use this tool for questions about a specific international match, teams,
    players, venues, dates, innings, batting, bowling, or match results in the
    saved scorecards. BM25 finds exact terms while Chroma finds semantically
    similar chunks; Reciprocal Rank Fusion combines the two ranked result
    lists. Returns up to ``limit`` scorecards with their source pages and text.
    This searches local saved data, not live data.
    """
    normalized_query = query.strip()
    if not normalized_query:
        raise ValueError("query must not be empty.")
    if limit < 1 or limit > 5:
        raise ValueError("limit must be between 1 and 5.")

    documents, index = await asyncio.to_thread(_load_scorecard_index)
    vector_store = await asyncio.to_thread(_get_scorecard_vector_store)
    lexical_scores = await asyncio.to_thread(
        index.get_scores, _tokenize_search_text(normalized_query)
    )
    lexical_ranked_indexes = [
        document_index
        for document_index in sorted(
            range(len(lexical_scores)),
            key=lambda document_index: lexical_scores[document_index],
            reverse=True,
        )
        if lexical_scores[document_index] > 0
    ]

    candidate_count = min(max(limit * 5, 20), 50)
    vector_results = await asyncio.to_thread(
        vector_store.similarity_search,
        normalized_query,
        candidate_count,
    )
    page_to_document = {
        page: document_index
        for document_index, document in enumerate(documents)
        for page in document["pages"]
    }
    vector_ranked_indexes: list[int] = []
    seen_vector_documents: set[int] = set()
    for vector_document in vector_results:
        page = vector_document.metadata.get("page")
        if not isinstance(page, int):
            continue
        document_index = page_to_document.get(page)
        if document_index is not None and document_index not in seen_vector_documents:
            vector_ranked_indexes.append(document_index)
            seen_vector_documents.add(document_index)

    reciprocal_rank_constant = 60
    fusion_scores: dict[int, float] = {}
    lexical_ranks = {
        document_index: rank
        for rank, document_index in enumerate(lexical_ranked_indexes, start=1)
    }
    vector_ranks = {
        document_index: rank
        for rank, document_index in enumerate(vector_ranked_indexes, start=1)
    }
    for ranked_indexes in (lexical_ranked_indexes, vector_ranked_indexes):
        for rank, document_index in enumerate(ranked_indexes, start=1):
            fusion_scores[document_index] = fusion_scores.get(document_index, 0.0) + (
                1.0 / (reciprocal_rank_constant + rank)
            )

    ranked_indexes = sorted(
        fusion_scores,
        key=lambda document_index: fusion_scores[document_index],
        reverse=True,
    )
    matches = [
        {
            "pages": documents[document_index]["pages"],
            "match": documents[document_index]["title"],
            "bm25_rank": lexical_ranks.get(document_index),
            "vector_rank": vector_ranks.get(document_index),
            "rrf_score": fusion_scores[document_index],
            "text": documents[document_index]["text"][:6000],
        }
        for document_index in ranked_indexes
    ][:limit]

    return json.dumps(
        {
            "source": INTERNATIONAL_SCORECARDS_PATH.name,
            "count": len(matches),
            "matches": matches,
        },
        indent=2,
        ensure_ascii=False,
    )


if __name__ == "__main__":
    mcp.run(transport="stdio")