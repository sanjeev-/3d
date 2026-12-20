# S3 (file contents by hash) and SQS (job events). The bucket already exists and is shared: Terraform only reads it,
# and touches its policy only when manage_bucket_policy is on.
data "aws_s3_bucket" "blobs" {
  bucket = var.bucket_name
}

data "aws_iam_policy_document" "bucket_tls_only" {
  statement {
    sid     = "RefuseNonTLS"
    effect  = "Deny"
    actions = ["s3:*"]
    resources = [
      data.aws_s3_bucket.blobs.arn,
      "${data.aws_s3_bucket.blobs.arn}/*",
    ]
    principals {
      type        = "*"
      identifiers = ["*"]
    }
    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_s3_bucket_policy" "blobs" {
  count  = var.manage_bucket_policy ? 1 : 0
  bucket = data.aws_s3_bucket.blobs.id
  policy = data.aws_iam_policy_document.bucket_tls_only.json
}

# job events, worker -> Django (DOLLY.md section 7.1): FIFO, grouped by job, deduplicated by <job>-<seq>,
# kept 14 days, poison messages to a dead-letter queue after 5 receives
resource "aws_sqs_queue" "events_dlq" {
  name                      = "${local.name}-events-dlq.fifo"
  fifo_queue                = true
  message_retention_seconds = 1209600
}

resource "aws_sqs_queue" "events" {
  name                        = "${local.name}-events.fifo"
  fifo_queue                  = true
  content_based_deduplication = false
  deduplication_scope         = "messageGroup"
  fifo_throughput_limit       = "perMessageGroupId"
  message_retention_seconds   = 1209600
  visibility_timeout_seconds  = 60
  receive_wait_time_seconds   = 20
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.events_dlq.arn
    maxReceiveCount     = 5
  })
}

resource "aws_ecr_repository" "backend" {
  name                 = "${local.name}-backend"
  image_tag_mutability = "MUTABLE"
  image_scanning_configuration {
    scan_on_push = true
  }
}

resource "aws_ecr_repository" "web" {
  name                 = "${local.name}-web"
  image_tag_mutability = "MUTABLE"
  image_scanning_configuration {
    scan_on_push = true
  }
}

resource "aws_ecr_lifecycle_policy" "keep_recent" {
  for_each   = { backend = aws_ecr_repository.backend.name, web = aws_ecr_repository.web.name }
  repository = each.value
  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Keep the last 20 images"
      selection    = { tagStatus = "any", countType = "imageCountMoreThan", countNumber = 20 }
      action       = { type = "expire" }
    }]
  })
}
