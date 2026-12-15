# Bootstrap stack (M8-2, D58): the one bucket that holds the Terraform state of the
# main stack. It is created first, by hand, from a person's terminal, and its own
# state stays in a local file (a bucket cannot hold the state of its own creation).
# Nothing here is destroyed with the demo: the state must outlive it.

terraform {
  required_version = ">= 1.11" # S3 native state locking (use_lockfile) needs 1.11

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.75"
    }
  }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      project = "pipeline-medic"
    }
  }
}

data "aws_caller_identity" "current" {}

locals {
  # The account id keeps the name unique: bucket names are global
  bucket = "pipeline-medic-tfstate-${data.aws_caller_identity.current.account_id}"
}

# No access logging: we alone read this bucket and a log bucket would cost a second one
resource "aws_s3_bucket" "state" {
  bucket = local.bucket

  lifecycle {
    prevent_destroy = true
  }
}

# Every version is kept for 90 days, so a bad apply can be rolled back
resource "aws_s3_bucket_versioning" "state" {
  bucket = aws_s3_bucket.state.id

  versioning_configuration {
    status = "Enabled"
  }
}

# trivy:ignore:AVD-AWS-0132:exp:2027-06-10 SSE-S3 (AWS-owned key) instead of a customer key, which costs $1 a month; the state holds no secret values
resource "aws_s3_bucket_server_side_encryption_configuration" "state" {
  bucket = aws_s3_bucket.state.id

  rule {
    bucket_key_enabled = true

    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_public_access_block" "state" {
  bucket = aws_s3_bucket.state.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "state" {
  bucket = aws_s3_bucket.state.id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "state" {
  bucket = aws_s3_bucket.state.id

  rule {
    id     = "expire-old-versions"
    status = "Enabled"

    filter {}

    noncurrent_version_expiration {
      noncurrent_days = 90
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }

  # Versioning must be on before the rule that refers to old versions
  depends_on = [aws_s3_bucket_versioning.state]
}

# Plain HTTP is refused, so the state never travels unencrypted
data "aws_iam_policy_document" "state_tls_only" {
  statement {
    sid       = "DenyInsecureTransport"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.state.arn, "${aws_s3_bucket.state.arn}/*"]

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

resource "aws_s3_bucket_policy" "state" {
  bucket = aws_s3_bucket.state.id
  policy = data.aws_iam_policy_document.state_tls_only.json

  depends_on = [aws_s3_bucket_public_access_block.state]
}
