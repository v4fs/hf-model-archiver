terraform {
  required_version = ">= 1.11" # S3 backend locking via use_lockfile

  # State lives in S3. The settings (bucket, key, region) are in backend.hcl, which ./archive
  # writes on first run; by hand: terraform init -backend-config=backend.hcl
  backend "s3" {}

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 5.40"
    }
  }
}

provider "aws" {
  region              = var.region
  allowed_account_ids = var.aws_account_id == null ? null : [var.aws_account_id]

  default_tags {
    tags = {
      Project   = var.name
      ManagedBy = "terraform"
    }
  }
}
