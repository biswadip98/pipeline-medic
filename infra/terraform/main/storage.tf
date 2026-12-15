# One private bucket for what the agent writes while it runs: the audit log (under
# audit/) and the model call cap's ledger (under ledger/, D29). The ledger is written
# with S3 conditional writes (If-Match / If-None-Match on PutObject), so two runs
# cannot both claim the last call; no DynamoDB table is needed (D58).

resource "aws_s3_bucket" "runtime" {
  bucket        = "pipeline-medic-runtime-${local.account_id}"
  force_destroy = true # `terraform destroy` empties it first

  # No access logging: the bucket is deleted after 7 days
}

# trivy:ignore:AVD-AWS-0132:exp:2027-06-10 SSE-S3 (AWS-owned key) instead of a customer key, which costs $1 a month; logs are redacted before they are written
resource "aws_s3_bucket_server_side_encryption_configuration" "runtime" {
  bucket = aws_s3_bucket.runtime.id

  rule {
    bucket_key_enabled = true

    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_public_access_block" "runtime" {
  bucket = aws_s3_bucket.runtime.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "runtime" {
  bucket = aws_s3_bucket.runtime.id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

# Nothing is kept longer than a week: the audit log is for the demo, not an archive
resource "aws_s3_bucket_lifecycle_configuration" "runtime" {
  bucket = aws_s3_bucket.runtime.id

  rule {
    id     = "expire-everything"
    status = "Enabled"

    filter {}

    expiration {
      days = var.retention_days
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }
}

data "aws_iam_policy_document" "runtime_tls_only" {
  statement {
    sid       = "DenyInsecureTransport"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.runtime.arn, "${aws_s3_bucket.runtime.arn}/*"]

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

resource "aws_s3_bucket_policy" "runtime" {
  bucket = aws_s3_bucket.runtime.id
  policy = data.aws_iam_policy_document.runtime_tls_only.json

  depends_on = [aws_s3_bucket_public_access_block.runtime]
}
