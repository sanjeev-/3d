# ECS Fargate: the app (web nginx + Django backend in one task, sharing localhost) behind the load balancer, and the
# events consumer. Both run the images CI pushes to ECR (docs/DEPLOY.md).
resource "aws_ecs_cluster" "main" {
  name = local.name
  setting {
    name  = "containerInsights"
    value = "disabled" # about $3/month per service when on; turn on if you need the metrics
  }
}

resource "aws_cloudwatch_log_group" "main" {
  name              = "/ecs/${local.name}"
  retention_in_days = var.log_retention_days
}

locals {
  backend_image = "${aws_ecr_repository.backend.repository_url}:${var.backend_image_tag}"
  web_image     = "${aws_ecr_repository.web.repository_url}:${var.web_image_tag}"

  # docs/DEPLOY.md, "Settings"
  backend_environment = [
    { name = "DEBUG", value = "false" },
    { name = "ALLOWED_HOSTS", value = "${var.domain},127.0.0.1,localhost" },
    { name = "CSRF_TRUSTED_ORIGINS", value = "https://${var.domain}" },
    { name = "BEHIND_TLS_PROXY", value = "true" },
    { name = "SECURE_SSL_REDIRECT", value = "true" },
    { name = "SECURE_COOKIES", value = "true" },
    { name = "SECURE_HSTS_SECONDS", value = "31536000" },
    { name = "SECURE_HSTS_INCLUDE_SUBDOMAINS", value = "true" },
    { name = "SECURE_HSTS_PRELOAD", value = "false" },
    { name = "DOLLY_BUCKET", value = var.bucket_name },
    { name = "DOLLY_PREFIX", value = local.prefix },
    { name = "DOLLY_AWS_PROFILE", value = "" },
    { name = "AWS_DEFAULT_REGION", value = var.region },
    { name = "DOLLY_EVENTS_QUEUE", value = aws_sqs_queue.events.url },
    { name = "LOG_LEVEL", value = "INFO" },
  ]
  backend_secrets = [
    { name = "SECRET_KEY", valueFrom = aws_secretsmanager_secret.secret_key.arn },
    { name = "DATABASE_URL", valueFrom = aws_secretsmanager_secret.database_url.arn },
    { name = "MODAL_TOKEN_ID", valueFrom = aws_secretsmanager_secret.modal_token_id.arn },
    { name = "MODAL_TOKEN_SECRET", valueFrom = aws_secretsmanager_secret.modal_token_secret.arn },
  ]
  logs = { for k in ["web", "backend", "consumer"] : k => {
    logDriver = "awslogs"
    options = {
      "awslogs-group"         = aws_cloudwatch_log_group.main.name
      "awslogs-region"        = var.region
      "awslogs-stream-prefix" = k
    }
  } }
}

resource "aws_ecs_task_definition" "app" {
  family                   = "${local.name}-app"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.app_cpu
  memory                   = var.app_memory
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.task.arn
  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  container_definitions = jsonencode([
    {
      name             = "backend"
      image            = local.backend_image
      essential        = true
      portMappings     = [{ containerPort = 8000, protocol = "tcp" }]
      environment      = local.backend_environment
      secrets          = local.backend_secrets
      logConfiguration = local.logs.backend
      healthCheck = {
        command     = ["CMD-SHELL", "python -c \"import urllib.request,sys; sys.exit(urllib.request.urlopen('http://127.0.0.1:8000/api/health/').status != 200)\""]
        interval    = 30
        timeout     = 5
        retries     = 3
        startPeriod = 60
      }
    },
    {
      name             = "web"
      image            = local.web_image
      essential        = true
      portMappings     = [{ containerPort = 80, protocol = "tcp" }]
      environment      = [{ name = "DOLLY_BACKEND", value = "127.0.0.1:8000" }]
      logConfiguration = local.logs.web
      dependsOn        = [{ containerName = "backend", condition = "HEALTHY" }]
    },
  ])
}

resource "aws_ecs_task_definition" "consumer" {
  family                   = "${local.name}-consumer"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 256
  memory                   = 512
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.task.arn
  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  container_definitions = jsonencode([{
    name             = "consumer"
    image            = local.backend_image
    essential        = true
    command          = ["python", "manage.py", "consume_events"]
    environment      = local.backend_environment
    secrets          = local.backend_secrets
    logConfiguration = local.logs.consumer
  }])
}

resource "aws_ecs_service" "app" {
  name                   = "${local.name}-app"
  cluster                = aws_ecs_cluster.main.id
  task_definition        = aws_ecs_task_definition.app.arn
  desired_count          = var.app_count
  launch_type            = "FARGATE"
  enable_execute_command = true
  # the backend migrates on start: never run an old and a new task side by side
  deployment_minimum_healthy_percent = 0
  deployment_maximum_percent         = 100
  health_check_grace_period_seconds  = 120

  network_configuration {
    subnets          = aws_subnet.public[*].id
    security_groups  = [aws_security_group.app.id]
    assign_public_ip = true # no NAT gateway (network.tf)
  }
  load_balancer {
    target_group_arn = aws_lb_target_group.app.arn
    container_name   = "web"
    container_port   = 80
  }
  depends_on = [aws_lb_listener.https]
}

resource "aws_ecs_service" "consumer" {
  name            = "${local.name}-consumer"
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.consumer.arn
  desired_count   = 1
  launch_type     = "FARGATE"

  network_configuration {
    subnets          = aws_subnet.public[*].id
    security_groups  = [aws_security_group.app.id]
    assign_public_ip = true
  }
}
