# Dolly on AWS (DOLLY.md section 10, docs/DEPLOY.md). Written, validated with `terraform validate`, never applied by
# an agent: only the owner runs plan/apply, with their own credentials.
terraform {
  required_version = ">= 1.6"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.80"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }

  # State: keep it in S3 once there is an account for it (uncomment, then `terraform init -migrate-state`).
  # backend "s3" {
  #   bucket = "12thststudio-3d"
  #   key    = "terraform/dolly-prod.tfstate"
  #   region = "us-east-1"
  # }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = {
      app = "dolly"
      env = var.env
    }
  }
}

data "aws_caller_identity" "current" {}

data "aws_availability_zones" "available" {
  state = "available"
}

locals {
  name   = "dolly-${var.env}"
  azs    = slice(data.aws_availability_zones.available.names, 0, 2)
  prefix = var.storage_prefix != "" ? var.storage_prefix : "dolly-${var.env}/"
}
