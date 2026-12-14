import math

import pytest

from opspilot_common.ai import MockAIClient, format_vector_literal
from opspilot_common.rag import HYBRID_RRF_SQL
from opspilot_api.routers.knowledge import chunk_markdown_sections


def test_chunk_markdown_sections_splits_by_h2() -> None:
    md = """# Refund Policy

## 7-Day Damaged Item Refund
Full refund within 7 days of delivery.

## Non-Refundable Cases
After 30 days no refund applies.
"""
    sections = chunk_markdown_sections("Refund Policy", md)
    assert len(sections) == 2
    assert sections[0][0] == "7-Day Damaged Item Refund"
    assert "7 days" in sections[0][1]
    assert sections[1][0] == "Non-Refundable Cases"


@pytest.mark.asyncio
async def test_mock_embedding_is_768d_unit_normalized_and_semantically_aligned() -> None:
    client = MockAIClient(dims=768)
    refund_policy_vec = await client.embed_text(
        "7-Day Damaged or Defective Item Refund full refund delivered"
    )
    refund_ticket_vec = await client.embed_text(
        "Damaged item delivered yesterday requesting full refund"
    )
    trial_ticket_vec = await client.embed_text(
        "Extend our free trial onboarding evaluation by 7 days"
    )

    assert len(refund_policy_vec) == 768
    norm = math.sqrt(sum(v * v for v in refund_policy_vec))
    assert math.isclose(norm, 1.0, rel_tol=1e-5)

    sim_refund = sum(a * b for a, b in zip(refund_policy_vec, refund_ticket_vec))
    sim_trial = sum(a * b for a, b in zip(refund_policy_vec, trial_ticket_vec))
    assert sim_refund > sim_trial

    literal = format_vector_literal(refund_policy_vec)
    assert literal.startswith("[") and literal.endswith("]")


def test_hybrid_rrf_sql_contains_both_vector_and_fts() -> None:
    sql_text = str(HYBRID_RRF_SQL)
    assert "embedding <=> CAST(:query_vec AS vector)" in sql_text
    assert "websearch_to_tsquery('english', :query_text)" in sql_text
    assert "FULL OUTER JOIN lexical" in sql_text
    assert "rrf_score" in sql_text
