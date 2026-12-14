variable "aws_region" {
  type        = string
  default     = "ap-south-1"
  description = "AWS region for OpsPilot resources"
}

variable "vpc_id" {
  type        = string
  description = "VPC ID shared by the EKS cluster and RDS"
}

variable "private_subnet_ids" {
  type        = list(string)
  description = "At least two private subnet IDs for the RDS DB subnet group"
}

variable "eks_node_security_group_id" {
  type        = string
  description = "Security group ID attached to EKS worker nodes allowed to reach Postgres 5432"
}

variable "eks_oidc_provider_arn" {
  type        = string
  description = "ARN of the EKS cluster IAM OIDC provider for IRSA"
}

variable "eks_oidc_provider_url" {
  type        = string
  description = "Issuer URL without https:// (e.g., oidc.eks.ap-south-1.amazonaws.com/id/XXXX)"
}

variable "db_username" {
  type    = string
  default = "opspilot"
}

variable "db_password" {
  type      = string
  sensitive = true
}

variable "gemini_api_key" {
  type      = string
  sensitive = true
}
