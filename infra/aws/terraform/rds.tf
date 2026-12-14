resource "aws_db_subnet_group" "opspilot" {
  name       = "opspilot-rds-subnets"
  subnet_ids = var.private_subnet_ids
}

resource "aws_security_group" "rds_pgvector" {
  name        = "opspilot-rds-sg"
  description = "Allow PostgreSQL 5432 only from EKS worker nodes"
  vpc_id      = var.vpc_id

  ingress {
    description     = "PostgreSQL from EKS nodes"
    from_port       = 5432
    to_port         = 5432
    protocol        = "tcp"
    security_groups = [var.eks_node_security_group_id]
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_db_instance" "opspilot" {
  identifier             = "opspilot-pgvector"
  engine                 = "postgres"
  engine_version         = "16.4"
  instance_class         = "db.t4g.micro"
  allocated_storage      = 20
  storage_type           = "gp3"
  storage_encrypted      = true
  db_name                = "opspilot"
  username               = var.db_username
  password               = var.db_password
  db_subnet_group_name   = aws_db_subnet_group.opspilot.name
  vpc_security_group_ids = [aws_security_group.rds_pgvector.id]
  publicly_accessible    = false
  multi_az               = false
  backup_retention_period = 7
  skip_final_snapshot    = true
}

resource "aws_secretsmanager_secret" "opspilot_runtime" {
  name                    = "opspilot/prod/runtime"
  recovery_window_in_days = 0
}

resource "aws_secretsmanager_secret_version" "opspilot_runtime" {
  secret_id = aws_secretsmanager_secret.opspilot_runtime.id
  secret_string = jsonencode({
    DATABASE_URL   = "postgresql+asyncpg://${var.db_username}:${var.db_password}@${aws_db_instance.opspilot.endpoint}/opspilot"
    GEMINI_API_KEY = var.gemini_api_key
  })
}
