"""Hardening: transactional outbox, partial pending index, needs_manual_review status, and TRUNCATE guard.

Revision ID: 0002_hardening_outbox_and_guardrails
Revises: 0001_initial_schema
Create Date: 2026-12-14
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0002_hardening_outbox_and_guardrails"
down_revision: Union[str, None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Expand ticket status constraint to support 'needs_manual_review' on proposal rejection
    op.drop_constraint("ck_tickets_status", "tickets", type_="check")
    op.create_check_constraint(
        "ck_tickets_status",
        "tickets",
        "status IN ('queued', 'processing', 'awaiting_approval', 'needs_manual_review', 'resolved', 'failed')",
    )

    # 2. Add triage_attempt and enforce at most one pending proposal per ticket regardless of action_type
    op.add_column(
        "proposed_actions",
        sa.Column("triage_attempt", sa.Integer(), nullable=False, server_default="1"),
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_proposed_actions_one_pending_per_ticket "
        "ON proposed_actions (ticket_id) WHERE approval_status = 'pending';"
    )

    # 3. Transactional Outbox table for atomic DB commit + SQS publishing
    op.create_table(
        "outbox_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("aggregate_type", sa.String(length=64), nullable=False),
        sa.Column("aggregate_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
        sa.Column(
            "next_attempt_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_outbox_events_aggregate_id", "outbox_events", ["aggregate_id"])
    op.execute(
        "CREATE INDEX ix_outbox_events_unpublished ON outbox_events (next_attempt_at) "
        "WHERE published_at IS NULL;"
    )

    # 4. Statement-level TRUNCATE protection on audit_logs.
    # Note: In production, pair this with a non-owner runtime DB role lacking TRUNCATE/TRIGGER privileges.
    op.execute(
        """
        CREATE TRIGGER trg_audit_logs_no_truncate
        BEFORE TRUNCATE ON audit_logs
        FOR EACH STATEMENT
        EXECUTE FUNCTION prevent_audit_log_mutation();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_audit_logs_no_truncate ON audit_logs;")
    op.execute("DROP INDEX IF EXISTS ix_outbox_events_unpublished;")
    op.drop_table("outbox_events")
    op.execute("DROP INDEX IF EXISTS uq_proposed_actions_one_pending_per_ticket;")
    op.drop_column("proposed_actions", "triage_attempt")
    op.drop_constraint("ck_tickets_status", "tickets", type_="check")
    op.create_check_constraint(
        "ck_tickets_status",
        "tickets",
        "status IN ('queued', 'processing', 'awaiting_approval', 'resolved', 'failed')",
    )
