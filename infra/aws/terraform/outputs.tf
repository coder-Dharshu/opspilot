output "rds_endpoint" {
  value = aws_db_instance.opspilot.endpoint
}

output "sqs_queue_url" {
  value = aws_sqs_queue.tickets.url
}

output "sqs_dlq_url" {
  value = aws_sqs_queue.tickets_dlq.url
}

output "ecr_repository_urls" {
  value = { for k, r in aws_ecr_repository.services : k => r.repository_url }
}

output "irsa_role_arn" {
  value = aws_iam_role.opspilot_pod.arn
}

output "runtime_secret_arn" {
  value = aws_secretsmanager_secret.opspilot_runtime.arn
}
