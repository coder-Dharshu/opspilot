from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from opspilot_common.ai import MockAIClient
from opspilot_worker.graph import build_triage_graph


@pytest.mark.asyncio
async def test_mock_ai_proposes_refund_without_mutating_orders() -> None:
    client = MockAIClient()
    order_id = str(uuid4())
    result = await client.generate_triage(
        ticket_subject="Broken package — refund please",
        ticket_body="Item arrived damaged yesterday",
        user_context={"id": str(uuid4()), "email": "buyer@example.com", "plan_tier": "pro"},
        orders_context=[{"id": order_id, "amount_paise": 149900, "status": "delivered"}],
        policy_chunks=[
            {
                "doc_title": "Refund Policy",
                "section": "7-Day Damaged or Defective Item Refund",
                "content": "Full refund within 7 days.",
            }
        ],
    )
    assert result.decision.action_type == "issue_refund"
    assert result.decision.action_payload.order_id == order_id
    assert result.decision.action_payload.amount_paise == 149900
    assert result.tokens_used > 0


@pytest.mark.asyncio
async def test_mock_ai_proposes_trial_extension() -> None:
    client = MockAIClient()
    result = await client.generate_triage(
        ticket_subject="Need more time for team evaluation",
        ticket_body="Can you extend our trial by 7 days for onboarding?",
        user_context={"id": str(uuid4()), "email": "trial@example.com", "plan_tier": "free"},
        orders_context=[],
        policy_chunks=[
            {
                "doc_title": "SLA & Trials",
                "section": "Courtesy Trial Extension Policy",
                "content": "Eligible for 7-day extension.",
            }
        ],
    )
    assert result.decision.action_type == "extend_trial"
    assert result.decision.action_payload.extend_days == 7


def test_langgraph_triage_workflow_compiles_with_all_four_nodes() -> None:
    compiled = build_triage_graph(session_factory=AsyncMock(), ai_client=MockAIClient())
    node_names = set(compiled.get_graph().nodes.keys())
    assert {"fetch_context", "hybrid_rag", "structured_triage", "persist_and_interrupt"}.issubset(
        node_names
    )
