#!/usr/bin/env bash
set -euo pipefail

echo "Bootstrapping LocalStack SQS queues (opspilot-tickets + DLQ)..."
awslocal sqs create-queue --queue-name opspilot-tickets-dlq >/dev/null
DLQ_URL=$(awslocal sqs get-queue-url --queue-name opspilot-tickets-dlq --query QueueUrl --output text)
DLQ_ARN=$(awslocal sqs get-queue-attributes --queue-url "$DLQ_URL" --attribute-names QueueArn --query Attributes.QueueArn --output text)

awslocal sqs create-queue \
  --queue-name opspilot-tickets \
  --attributes "{\"VisibilityTimeout\":\"30\",\"RedrivePolicy\":\"{\\\"deadLetterTargetArn\\\":\\\"${DLQ_ARN}\\\",\\\"maxReceiveCount\\\":\\\"3\\\"}\"}" >/dev/null

echo "SQS queues ready: opspilot-tickets -> DLQ=$DLQ_ARN"
