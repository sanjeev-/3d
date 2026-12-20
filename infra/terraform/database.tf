# Postgres is the source of truth (DOLLY.md section 6.3): automated backups with point-in-time recovery, deletion
# protection, and a final snapshot if it is ever deleted on purpose.
resource "random_password" "db" {
  length  = 32
  special = false
}

resource "aws_db_subnet_group" "main" {
  name       = local.name
  subnet_ids = aws_subnet.private[*].id
}

resource "aws_db_instance" "main" {
  identifier                 = local.name
  engine                     = "postgres"
  engine_version             = "16"
  instance_class             = var.db_instance_class
  allocated_storage          = var.db_allocated_storage
  max_allocated_storage      = var.db_allocated_storage * 5
  storage_type               = "gp3"
  storage_encrypted          = true
  db_name                    = "dolly"
  username                   = "dolly"
  password                   = random_password.db.result
  db_subnet_group_name       = aws_db_subnet_group.main.name
  vpc_security_group_ids     = [aws_security_group.db.id]
  publicly_accessible        = false
  backup_retention_period    = var.db_backup_retention_days
  backup_window              = "08:00-08:30"
  maintenance_window         = "sun:09:00-sun:09:30"
  auto_minor_version_upgrade = true
  deletion_protection        = true
  skip_final_snapshot        = false
  final_snapshot_identifier  = "${local.name}-final"
  copy_tags_to_snapshot      = true
}
