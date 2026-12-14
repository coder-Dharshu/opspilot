import asyncio
import logging
import signal
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from opspilot_common.ai import get_ai_client
from opspilot_common.config import get_settings
from opspilot_common.db import get_session_factory
from opspilot_common.models import AuditLog, OutboxEvent, Ticket
from opspilot_common.queue import QueueBackend, QueueMessage, get_queue_backend

from .graph import build_triage_graph

logger = logging.getLogger("opspilot.worker")


async def mark_ticket_failed(ticket_id: UUID, reason: str) -> None:
    factory = get_session_factory()
    async with factory() as session:
        async with session.begin():
            ticket = (
                (await session.execute(select(Ticket).where(Ticket.id == ticket_id).with_for_update()))
                .scalars()
                .first()
            )
            if ticket is not None:
                prev_status = ticket.status
                ticket.status = "failed"
                session.add(
                    AuditLog(
                        ticket_id=ticket.id,
                        action_id=None,
                        actor_id="langgraph-worker",
                        event_type="triage_failed",
                        before_state={"status": prev_status},
                        after_state={"status": "failed", "error": reason},
                    )
                )


async def relay_outbox_batch(
    session_factory: async_sessionmaker[AsyncSession],
    queue: QueueBackend,
    batch_size: int = 10,
) -> int:
    """
    Transactional Outbox Relay: picks unpublished outbox rows using FOR UPDATE SKIP LOCKED,
    publishes them to SQS, and marks published_at. Prevents DB-commit / SQS-publish drift.
    """
    published_count = 0
    now = datetime.now(timezone.utc)
    async with session_factory() as session:
        async with session.begin():
            events = (
                (
                    await session.execute(
                        select(OutboxEvent)
                        .where(
                            OutboxEvent.published_at.is_(None),
                            OutboxEvent.next_attempt_at <= now,
                        )
                        .order_by(OutboxEvent.created_at.asc())
                        .limit(batch_size)
                        .with_for_update(skip_locked=True)
                    )
                )
                .scalars()
                .all()
            )
            for evt in events:
                ticket_id = UUID(str(evt.payload["ticket_id"]))
                try:
                    await queue.enqueue_ticket(ticket_id)
                    evt.published_at = datetime.now(timezone.utc)
                    published_count += 1
                except Exception as exc:
                    evt.attempts += 1
                    evt.last_error = str(exc)
                    backoff_s = min(60, 2 ** min(evt.attempts, 5))
                    evt.next_attempt_at = datetime.now(timezone.utc) + timedelta(seconds=backoff_s)
    return published_count


async def process_message(
    msg: QueueMessage,
    compiled_graph,
    queue: QueueBackend,
    max_receive_count: int = 3,
) -> None:
    try:
        logger.info(
            "Processing ticket %s (receive_count=%d)",
            msg.ticket_id,
            msg.approximate_receive_count,
        )
        result = await compiled_graph.ainvoke({"ticket_id": msg.ticket_id})
        await queue.delete_message(msg.receipt_handle)
        logger.info(
            "Completed triage for ticket %s -> action_id=%s",
            msg.ticket_id,
            result.get("action_id"),
        )
    except Exception as exc:
        logger.exception("Error triaging ticket %s: %s", msg.ticket_id, exc)
        if msg.approximate_receive_count >= max_receive_count:
            await mark_ticket_failed(msg.ticket_id, str(exc))
        # Intentionally do not delete_message so SQS visibility timeout expires and redrives to DLQ.


async def _outbox_sweeper_loop(
    session_factory: async_sessionmaker[AsyncSession],
    queue: QueueBackend,
    stop_event: asyncio.Event,
) -> None:
    while not stop_event.is_set():
        try:
            count = await relay_outbox_batch(session_factory, queue)
            if count > 0:
                logger.info("Outbox relay published %d pending ticket events to SQS", count)
        except Exception as exc:
            logger.exception("Outbox relay error: %s", exc)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=3.0)
        except TimeoutError:
            pass


async def _sqs_consumer_loop(
    compiled_graph,
    queue: QueueBackend,
    stop_event: asyncio.Event,
) -> None:
    while not stop_event.is_set():
        try:
            messages = await queue.receive_tickets(max_messages=5, wait_time_seconds=10)
            if not messages:
                continue
            await asyncio.gather(*(process_message(m, compiled_graph, queue) for m in messages))
        except Exception as exc:
            logger.exception("Worker poll error: %s", exc)
            await asyncio.sleep(3)


async def run_worker_loop() -> None:
    settings = get_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    session_factory = get_session_factory()
    ai_client = get_ai_client(settings)
    queue = get_queue_backend()
    compiled_graph = build_triage_graph(session_factory, ai_client)

    stop_event = asyncio.Event()

    def _request_stop() -> None:
        logger.info("Shutdown signal received, finishing current batch...")
        stop_event.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _request_stop)
        except NotImplementedError:
            pass

    logger.info("OpsPilot LangGraph worker & outbox relay started (queue=%s)", settings.sqs_queue_url)
    await asyncio.gather(
        _sqs_consumer_loop(compiled_graph, queue, stop_event),
        _outbox_sweeper_loop(session_factory, queue, stop_event),
    )
    logger.info("OpsPilot worker exited cleanly.")


if __name__ == "__main__":
    asyncio.run(run_worker_loop())
