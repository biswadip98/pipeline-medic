"""Where the chunks and their vectors live: Postgres, or memory for tests."""

from typing import Protocol

import psycopg
from psycopg import sql

from agent.rag.chunks import Chunk
from agent.rag.embed import DIMENSIONS

DEFAULT_URL = "postgresql://pipelinemedic@127.0.0.1:5432/pipelinemedic"


class Store(Protocol):
    def replace(self, chunks: list[Chunk], vectors: list[list[float]]) -> None:
        """Forget what was there and keep these."""
        ...

    def similarities(self, vector: list[float]) -> list[tuple[Chunk, float]]:
        """Every chunk with its cosine similarity to the vector."""
        ...


class MemoryStore:
    def __init__(self) -> None:
        self.rows: list[tuple[Chunk, list[float]]] = []

    def replace(self, chunks: list[Chunk], vectors: list[list[float]]) -> None:
        self.rows = list(zip(chunks, vectors, strict=True))

    def similarities(self, vector: list[float]) -> list[tuple[Chunk, float]]:
        return [
            (chunk, sum(a * b for a, b in zip(vector, other, strict=True)))
            for chunk, other in self.rows
        ]


class PgStore:
    """A pgvector table. A few dozen rows, so no search index is needed."""

    def __init__(self, url: str = DEFAULT_URL, table: str = "runbook_chunks") -> None:
        self.url = url
        self.table = sql.Identifier(table)

    def replace(self, chunks: list[Chunk], vectors: list[list[float]]) -> None:
        rows = [
            (c.runbook_id, c.section, c.text, str(vector))
            for c, vector in zip(chunks, vectors, strict=True)
        ]
        # One transaction: a failure leaves the old index as it was
        with psycopg.connect(self.url) as connection, connection.cursor() as cursor:
            cursor.execute("CREATE EXTENSION IF NOT EXISTS vector")
            cursor.execute(sql.SQL("DROP TABLE IF EXISTS {}").format(self.table))
            cursor.execute(
                sql.SQL(
                    "CREATE TABLE {} (runbook_id text NOT NULL, section text NOT NULL,"
                    " body text NOT NULL, embedding vector({}) NOT NULL)"
                ).format(self.table, sql.Literal(DIMENSIONS))
            )
            cursor.executemany(
                sql.SQL("INSERT INTO {} VALUES (%s, %s, %s, %s::vector)").format(
                    self.table
                ),
                rows,
            )

    def similarities(self, vector: list[float]) -> list[tuple[Chunk, float]]:
        # <=> is pgvector's cosine distance, so 1 minus it is the similarity
        query = sql.SQL(
            "SELECT runbook_id, section, body, 1 - (embedding <=> %s::vector) FROM {}"
        ).format(self.table)
        with psycopg.connect(self.url) as connection:
            rows = connection.execute(query, (str(vector),)).fetchall()
        return [(Chunk(r, s, body), float(score)) for r, s, body, score in rows]
