output "load_balancer_dns" {
  description = "Point var.domain at this (a CNAME, or an alias record in Route 53)."
  value       = aws_lb.main.dns_name
}

output "ecr_backend" {
  value = aws_ecr_repository.backend.repository_url
}

output "ecr_web" {
  value = aws_ecr_repository.web.repository_url
}

output "events_queue_url" {
  value = aws_sqs_queue.events.url
}

output "events_dead_letter_queue_url" {
  value = aws_sqs_queue.events_dlq.url
}

output "database_endpoint" {
  value = aws_db_instance.main.address
}

output "storage_prefix" {
  value = local.prefix
}

output "workers_iam_user" {
  description = "Create an access key for this user and store it as the Modal secret dolly-<env>-aws."
  value       = aws_iam_user.workers.name
}

output "modal_token_secrets" {
  description = "Put the Modal token in these before the first deploy."
  value       = [aws_secretsmanager_secret.modal_token_id.name, aws_secretsmanager_secret.modal_token_secret.name]
}

output "ecs_cluster" {
  value = aws_ecs_cluster.main.name
}
