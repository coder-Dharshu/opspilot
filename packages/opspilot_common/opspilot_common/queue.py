import asyncio
import json
from dataclasses import dataclass
from typing import Any, Protocol
from uuid import UUID

import boto3
from botocore.exceptions import ClientError

from .config import Settings, get_settings


@dataclass(slots=True)
class QueueMessage:
    receipt_handle: str
    ticket_id: UUID
    body: dict[str, Any]
    approximate_receive_count: int = 1


class QueueBackend(Protocol):
    async def enqueue_ticket(self, ticket_id: UUID) -> str: ...
    async def receive_tickets(self, max_messages: int = 5, wait_time_seconds: int = 20) -> list[QueueMessage]: ...
    async def delete_message(self, receipt_handle: str) -> None: ...
    async def health_check(self) -> bool: ...


class SQSQueueBackend:
    """Async wrapper over boto3 SQS client (works identically against LocalStack and AWS SQS)."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        client_kwargs: dict[str, Any] = {"region_name": self._settings.aws_region}
        if self._settings.aws_endpoint_url:
            client_kwargs["endpoint_url"] = self._settings.aws_endpoint_url
        if self._settings.aws_access_key_id and self._settings.aws_secret_access_key:
            client_kwargs["aws_access_key_id"] = self._settings.aws_access_key_id
            client_kwargs["aws_secret_access_key"] = self._settings.aws_secret_access_key
        self._client = boto3.client("sqs", **client_kwargs)
        self._queue_url = self._settings.sqs_queue_url

    async def enqueue_ticket(self, ticket_id: UUID) -> str:
        payload = json.dumps({"ticket_id": str(ticket_id)})
        resp = await asyncio.to_thread(
            self._client.send_message,
            QueueUrl=self._queue_url,
            MessageBody=payload,
        )
        return str(resp["MessageId"])

    async def receive_tickets(
        self, max_messages: int = 5, wait_time_seconds: int = 20
    ) -> list[QueueMessage]:
        resp = await asyncio.to_thread(
            self._client.receive_message,
            QueueUrl=self._queue_url,
            MaxNumberOfMessages=max_messages,
            WaitTimeSeconds=wait_time_seconds,
            AttributeNames=["ApproximateReceiveCount"],
        )
        messages: list[QueueMessage] = []
        for raw in resp.get("Messages", []):
            parsed = json.loads(raw["Body"])
            attrs = raw.get("Attributes", {})
            messages.append(
                QueueMessage(
                    receipt_handle=raw["ReceiptHandle"],
                    ticket_id=UUID(parsed["ticket_id"]),
                    body=parsed,
                    approximate_receive_count=int(attrs.get("ApproximateReceiveCount", "1")),
                )
            )
        return messages

    async def delete_message(self, receipt_handle: str) -> None:
        await asyncio.to_thread(
            self._client.delete_message,
            QueueUrl=self._queue_url,
            ReceiptHandle=receipt_handle,
        )

    async def health_check(self) -> bool:
        try:
            await asyncio.to_thread(
                self._client.get_queue_attributes,
                QueueUrl=self._queue_url,
                AttributeNames=["ApproximateNumberOfMessages"],
            )
            return True
        except ClientError:
            return False


_queue_backend: SQSQueueBackend | None = None


def get_queue_backend() -> SQSQueueBackend:
    global _queue_backend
    if _queue_backend is None:
        _queue_backend = SQSQueueBackend()
    return _queue_backend
