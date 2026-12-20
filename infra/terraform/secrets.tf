# Secrets the tasks read at start (docs/DEPLOY.md). Terraform makes the ones it can generate; the Modal token is
# yours to put in after the first apply (aws secretsmanager put-secret-value), so it never sits in Terraform state.
resource "random_password" "django" {
  length  = 64
  special = false
}

resource "aws_secretsmanager_secret" "secret_key" {
  name = "${local.name}/secret-key"
}

resource "aws_secretsmanager_secret_version" "secret_key" {
  secret_id     = aws_secretsmanager_secret.secret_key.id
  secret_string = random_password.django.result
}

resource "aws_secretsmanager_secret" "database_url" {
  name = "${local.name}/database-url"
}

resource "aws_secretsmanager_secret_version" "database_url" {
  secret_id     = aws_secretsmanager_secret.database_url.id
  secret_string = "postgres://${aws_db_instance.main.username}:${random_password.db.result}@${aws_db_instance.main.address}:${aws_db_instance.main.port}/${aws_db_instance.main.db_name}"
}

resource "aws_secretsmanager_secret" "modal_token_id" {
  name = "${local.name}/modal-token-id"
}

resource "aws_secretsmanager_secret" "modal_token_secret" {
  name = "${local.name}/modal-token-secret"
}
