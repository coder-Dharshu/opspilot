from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from .ai import format_vector_literal


@dataclass(slots=True)
class RetrievedChunk:
    id: UUID
    doc_title: str
    section: str
    content: str
    metadata: dict[str, Any]
    cosine_similarity: float
    fts_rank: float
    rrf_score: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "doc_title": self.doc_title,
            "section": self.section,
            "content": self.content,
            "metadata": self.metadata,
            "cosine_similarity": round(self.cosine_similarity, 4),
            "fts_rank": round(self.fts_rank, 4),
            "rrf_score": round(self.rrf_score, 6),
        }


HYBRID_RRF_SQL = text(
    """
    WITH semantic AS (
        SELECT
            id,
            1 - (embedding <=> CAST(:query_vec AS vector)) AS cosine_similarity,
            ROW_NUMBER() OVER (ORDER BY embedding <=> CAST(:query_vec AS vector)) AS sem_rank
        FROM knowledge_chunks
        ORDER BY embedding <=> CAST(:query_vec AS vector)
        LIMIT :candidate_k
    ),
    lexical AS (
        SELECT
            id,
            ts_rank_cd(content_tsv, websearch_to_tsquery('english', :query_text)) AS fts_rank,
            ROW_NUMBER() OVER (
                ORDER BY ts_rank_cd(content_tsv, websearch_to_tsquery('english', :query_text)) DESC
            ) AS lex_rank
        FROM knowledge_chunks
        WHERE content_tsv @@ websearch_to_tsquery('english', :query_text)
        ORDER BY fts_rank DESC
        LIMIT :candidate_k
    ),
    fused AS (
        SELECT
            COALESCE(s.id, l.id) AS id,
            COALESCE(s.cosine_similarity, 0.0) AS cosine_similarity,
            COALESCE(l.fts_rank, 0.0) AS fts_rank,
            (
                COALESCE(1.0 / (:rrf_k + s.sem_rank), 0.0) +
                COALESCE(1.0 / (:rrf_k + l.lex_rank), 0.0)
            ) AS rrf_score
        FROM semantic s
        FULL OUTER JOIN lexical l ON s.id = l.id
    )
    SELECT
        kc.id,
        kc.doc_title,
        kc.section,
        kc.content,
        kc.metadata,
        f.cosine_similarity,
        f.fts_rank,
        f.rrf_score
    FROM fused f
    JOIN knowledge_chunks kc ON kc.id = f.id
    ORDER BY f.rrf_score DESC, f.cosine_similarity DESC
    LIMIT :top_k
    """
)


async def hybrid_search_knowledge(
    session: AsyncSession,
    *,
    query_text: str,
    query_embedding: list[float],
    top_k: int = 4,
    candidate_k: int = 20,
    rrf_k: int = 60,
) -> list[RetrievedChunk]:
    """
    Hybrid RAG query combining pgvector HNSW cosine similarity and PostgreSQL GIN FTS
    via Reciprocal Rank Fusion (RRF) inside a single SQL round-trip.
    """
    await session.execute(text("SET LOCAL hnsw.ef_search = 64"))
    rows = (
        await session.execute(
            HYBRID_RRF_SQL,
            {
                "query_vec": format_vector_literal(query_embedding),
                "query_text": query_text,
                "candidate_k": candidate_k,
                "rrf_k": rrf_k,
                "top_k": top_k,
            },
        )
    ).mappings()

    return [
        RetrievedChunk(
            id=row["id"],
            doc_title=row["doc_title"],
            section=row["section"],
            content=row["content"],
            metadata=row["metadata"] or {},
            cosine_similarity=float(row["cosine_similarity"]),
            fts_rank=float(row["fts_rank"]),
            rrf_score=float(row["rrf_score"]),
        )
        for row in rows
    ]
