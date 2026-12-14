import re

from fastapi import APIRouter, Depends
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from opspilot_common.ai import AIClient, get_ai_client
from opspilot_common.auth import AuthenticatedAgent
from opspilot_common.db import get_db_session
from opspilot_common.models import KnowledgeChunk

from ..deps import get_current_agent
from ..schemas import KnowledgeChunkSummary, KnowledgeIngestRequest, KnowledgeIngestResponse

router = APIRouter(tags=["knowledge"])


def chunk_markdown_sections(doc_title: str, markdown_content: str) -> list[tuple[str, str]]:
    """Split markdown by level-2 headings (## Section) while preserving non-empty content."""
    lines = markdown_content.splitlines()
    sections: list[tuple[str, str]] = []
    current_section = "Overview"
    buffer: list[str] = []

    for line in lines:
        heading_match = re.match(r"^##\s+(.+)$", line.strip())
        if heading_match:
            body = "\n".join(buffer).strip()
            if body:
                sections.append((current_section, body))
            current_section = heading_match.group(1).strip()
            buffer = []
        else:
            if not line.strip().startswith("# "):
                buffer.append(line)

    tail = "\n".join(buffer).strip()
    if tail:
        sections.append((current_section, tail))

    if not sections and markdown_content.strip():
        sections.append((doc_title, markdown_content.strip()))
    return sections


def get_ai() -> AIClient:
    return get_ai_client()


@router.get("/knowledge", response_model=list[KnowledgeChunkSummary])
async def list_knowledge(
    session: AsyncSession = Depends(get_db_session),
) -> list[KnowledgeChunkSummary]:
    rows = (
        (
            await session.execute(
                select(KnowledgeChunk).order_by(KnowledgeChunk.doc_title, KnowledgeChunk.section)
            )
        )
        .scalars()
        .all()
    )
    return [
        KnowledgeChunkSummary(
            id=r.id,
            doc_title=r.doc_title,
            section=r.section,
            content=r.content,
            metadata=r.chunk_metadata,
            updated_at=r.updated_at,
        )
        for r in rows
    ]


@router.post("/knowledge/ingest", response_model=KnowledgeIngestResponse)
async def ingest_knowledge(
    payload: KnowledgeIngestRequest,
    _agent: AuthenticatedAgent = Depends(get_current_agent),
    session: AsyncSession = Depends(get_db_session),
    ai_client: AIClient = Depends(get_ai),
) -> KnowledgeIngestResponse:
    sections = chunk_markdown_sections(payload.doc_title, payload.markdown_content)
    embeddings: list[list[float]] = []
    for section_name, body in sections:
        embed_input = f"{payload.doc_title} - {section_name}\n{body}"
        embeddings.append(await ai_client.embed_text(embed_input))

    async with session.begin():
        await session.execute(
            delete(KnowledgeChunk).where(KnowledgeChunk.doc_title == payload.doc_title)
        )
        for (section_name, body), vector in zip(sections, embeddings, strict=True):
            session.add(
                KnowledgeChunk(
                    doc_title=payload.doc_title,
                    section=section_name,
                    content=body,
                    embedding=vector,
                    chunk_metadata=payload.metadata,
                )
            )

    return KnowledgeIngestResponse(
        doc_title=payload.doc_title,
        chunks_upserted=len(sections),
        sections=[name for name, _ in sections],
    )
