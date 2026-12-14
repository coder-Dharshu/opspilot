import asyncio
import logging
import signal
from uuid import UUID

from sqlalchemy import select

from opspilot_common.ai import get_ai_client
from opspilot_common.config import get_settings
from opspilot_common.db import get_session_factory
from opspilot_common.models import AuditLog, Ticket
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

    logger.info("OpsPilot LangGraph worker started (queue=%s)", settings.sqs_queue_url)
    while not stop_event.is_set():
        try:
            messages = await queue.receive_tickets(max_messages=5, wait_time_seconds=10)
            if not messages:
                continue
            await asyncio.gather(
                *(process_message(m, compiled_graph, queue) for m in messages)
            )
        except Exception as exc:
            logger.exception("Worker poll error: %s", exc)
            await asyncio.sleep(3)

    logger.info("OpsPilot worker exited cleanly.")


if __name__ == "__main__":
    asyncio.run(run_worker_loop())
