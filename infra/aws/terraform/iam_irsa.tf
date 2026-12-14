data "aws_iam_policy_document" "irsa_assume_role" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [var.eks_oidc_provider_arn]
    }

    condition {
      test     = "StringEquals"
      variable = "${var.eks_oidc_provider_url}:sub"
      values   = ["system:serviceaccount:opspilot:opspilot-sa"]
    }

    condition {
      test     = "StringEquals"
      variable = "${var.eks_oidc_provider_url}:aud"
      values   = ["sts.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "opspilot_pod" {
  name               = "opspilot-eks-pod-role"
  assume_role_policy = data.aws_iam_policy_document.irsa_assume_role.json
}

resource "aws_iam_policy" "opspilot_pod_policy" {
  name = "opspilot-eks-pod-policy"
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "SQSTicketQueueAccess"
        Effect = "Allow"
        Action = [
          "sqs:SendMessage",
          "sqs:ReceiveMessage",
          "sqs:DeleteMessage",
          "sqs:GetQueueAttributes",
          "sqs:GetQueueUrl"
        ]
        Resource = [
          aws_sqs_queue.tickets.arn,
          aws_sqs_queue.tickets_dlq.arn
        ]
      },
      {
        Sid    = "SecretsManagerReadRuntime"
        Effect = "Allow"
        Action = [
          "secretsmanager:GetSecretValue",
          "secretsmanager:DescribeSecret"
        ]
        Resource = [aws_secretsmanager_secret.opspilot_runtime.arn]
      }
    ]
  })
}

resource "aws_iam_role_policy_attachment" "opspilot_pod_attach" {
  role       = aws_iam_role.opspilot_pod.name
  policy_arn = aws_iam_policy.opspilot_pod_policy.arn
}
