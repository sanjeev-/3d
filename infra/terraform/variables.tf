variable "env" {
  description = "Environment name; resources are called dolly-<env>-*."
  type        = string
  default     = "prod"
}

variable "region" {
  type    = string
  default = "us-east-1"
}

variable "domain" {
  description = "The site's host name, e.g. dolly.example.com (ALLOWED_HOSTS and CSRF_TRUSTED_ORIGINS)."
  type        = string
}

variable "certificate_arn" {
  description = "An ACM certificate for var.domain, in var.region (create and validate it first)."
  type        = string
}

variable "bucket_name" {
  description = "The existing S3 bucket that holds Dolly's blobs. Terraform reads it; it never creates or deletes it."
  type        = string
  default     = "12thststudio-3d"
}

variable "storage_prefix" {
  description = "Key prefix in the bucket for this environment (default dolly-<env>/)."
  type        = string
  default     = ""
}

variable "manage_bucket_policy" {
  description = "Attach a bucket policy that refuses non-TLS access. Off by default: a bucket has one policy, and this would replace any policy the bucket already has."
  type        = bool
  default     = false
}

variable "vpc_cidr" {
  type    = string
  default = "10.42.0.0/16"
}

variable "backend_image_tag" {
  description = "Tag of dolly-<env>-backend in ECR to run."
  type        = string
  default     = "latest"
}

variable "web_image_tag" {
  description = "Tag of dolly-<env>-web in ECR to run."
  type        = string
  default     = "latest"
}

variable "app_cpu" {
  description = "Fargate CPU units for the app task (web + backend)."
  type        = number
  default     = 512
}

variable "app_memory" {
  type    = number
  default = 1024
}

variable "app_count" {
  description = "Running app tasks. Keep 1 until migrations run as a separate step (the backend migrates on start)."
  type        = number
  default     = 1
}

variable "db_instance_class" {
  type    = string
  default = "db.t4g.micro"
}

variable "db_allocated_storage" {
  description = "GiB."
  type        = number
  default     = 20
}

variable "db_backup_retention_days" {
  description = "Automated backups with point-in-time recovery."
  type        = number
  default     = 14
}

variable "log_retention_days" {
  type    = number
  default = 30
}
