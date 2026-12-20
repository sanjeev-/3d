# Who may do what. The tasks get a role scoped to this environment's prefix and queues; the Modal workers get an IAM
# user with the same scope (create its access key yourself and store it as the Modal secret dolly-<env>-aws, so the
# key never sits in Terraform state). Never account root keys (DOLLY.md section 7.1).
data "aws_iam_policy_document" "ecs_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
  }
}

# pulling images, writing logs and reading this environment's secrets, for ECS itself
resource "aws_iam_role" "execution" {
  name               = "${local.name}-ecs-execution"
  assume_role_policy = data.aws_iam_policy_document.ecs_assume.json
}

resource "aws_iam_role_policy_attachment" "execution" {
  role       = aws_iam_role.execution.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

data "aws_iam_policy_document" "read_secrets" {
  statement {
    actions = ["secretsmanager:GetSecretValue"]
    resources = [
      aws_secretsmanager_secret.secret_key.arn,
      aws_secretsmanager_secret.database_url.arn,
      aws_secretsmanager_secret.modal_token_id.arn,
      aws_secretsmanager_secret.modal_token_secret.arn,
    ]
  }
}

resource "aws_iam_role_policy" "execution_secrets" {
  name   = "read-secrets"
  role   = aws_iam_role.execution.id
  policy = data.aws_iam_policy_document.read_secrets.json
}

# what Dolly's own code may do: blobs under this environment's prefix, and the events queue
data "aws_iam_policy_document" "storage" {
  statement {
    sid       = "Blobs"
    actions   = ["s3:GetObject", "s3:PutObject"] # HeadObject and presigned GETs use s3:GetObject
    resources = ["${data.aws_s3_bucket.blobs.arn}/${local.prefix}*"]
  }
  statement {
    sid       = "ListOwnPrefix"
    actions   = ["s3:ListBucket"]
    resources = [data.aws_s3_bucket.blobs.arn]
    # a HEAD of a missing blob needs ListBucket to get 404 (not 403), and carries no s3:prefix: IfExists lets it through
    # while explicit listings stay limited to this environment's prefix
    condition {
      test     = "StringLikeIfExists"
      variable = "s3:prefix"
      values   = ["${local.prefix}*"]
    }
  }
}

data "aws_iam_policy_document" "task" {
  source_policy_documents = [data.aws_iam_policy_document.storage.json]
  statement {
    sid       = "ConsumeEvents"
    actions   = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueUrl", "sqs:GetQueueAttributes", "sqs:ChangeMessageVisibility"]
    resources = [aws_sqs_queue.events.arn]
  }
}

resource "aws_iam_role" "task" {
  name               = "${local.name}-task"
  assume_role_policy = data.aws_iam_policy_document.ecs_assume.json
}

resource "aws_iam_role_policy" "task" {
  name   = "dolly"
  role   = aws_iam_role.task.id
  policy = data.aws_iam_policy_document.task.json
}

# the Modal workers: blobs under the prefix, and sending job events
data "aws_iam_policy_document" "workers" {
  source_policy_documents = [data.aws_iam_policy_document.storage.json]
  statement {
    sid       = "SendEvents"
    actions   = ["sqs:SendMessage", "sqs:GetQueueUrl"]
    resources = [aws_sqs_queue.events.arn]
  }
}

resource "aws_iam_user" "workers" {
  name = "${local.name}-workers"
}

resource "aws_iam_user_policy" "workers" {
  name   = "dolly-workers"
  user   = aws_iam_user.workers.name
  policy = data.aws_iam_policy_document.workers.json
}
