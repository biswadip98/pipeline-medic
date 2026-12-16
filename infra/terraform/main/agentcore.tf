# The agent in AgentCore Runtime (M8-3b, D60). It runs the container built by the
# deploy-agent workflow. Nothing here is applied without a person (the plan is read first).

# ---- the role the runtime runs as

data "aws_iam_policy_document" "runtime_trust" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["bedrock-agentcore.amazonaws.com"]
    }

    # Only AgentCore resources of this account may use the role (confused deputy)
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }

    condition {
      test     = "ArnLike"
      variable = "aws:SourceArn"
      values   = ["arn:aws:bedrock-agentcore:${var.region}:${local.account_id}:*"]
    }
  }
}

resource "aws_iam_role" "agent_runtime" {
  name               = "pipeline-medic-agent-runtime"
  description        = "What the agent container can do in AWS: read one secret, use the ledger, pull its image, write logs"
  assume_role_policy = data.aws_iam_policy_document.runtime_trust.json
}

data "aws_iam_policy_document" "agent_runtime" {
  statement {
    sid       = "PullTheAgentImage"
    actions   = ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer"]
    resources = [aws_ecr_repository.agent.arn]
  }

  statement {
    sid       = "EcrLogin"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"] # this call cannot be limited to a repository
  }

  statement {
    sid       = "ReadTheGroqKey"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [aws_secretsmanager_secret.groq_api_key.arn]
  }

  # No s3:ListBucket on purpose: the audit/ prefix and everything else stay out of
  # reach. The code copes with S3 answering AccessDenied for a ledger not made yet
  statement {
    sid       = "UseTheCallLedger"
    actions   = ["s3:GetObject", "s3:PutObject"]
    resources = ["${aws_s3_bucket.runtime.arn}/ledger/*"]
  }

  # AgentCore's own log groups only. The runtime's group is made below; the create
  # permission is the safety net if the service names its group differently
  statement {
    sid       = "WriteLogs"
    actions   = ["logs:CreateLogGroup", "logs:DescribeLogStreams"]
    resources = ["arn:aws:logs:${var.region}:${local.account_id}:log-group:/aws/bedrock-agentcore/runtimes/*"]
  }

  statement {
    sid       = "WriteLogEvents"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["arn:aws:logs:${var.region}:${local.account_id}:log-group:/aws/bedrock-agentcore/runtimes/*:log-stream:*"]
  }

  statement {
    sid       = "FindLogGroups"
    actions   = ["logs:DescribeLogGroups"]
    resources = ["arn:aws:logs:${var.region}:${local.account_id}:log-group:*"]
  }
}

resource "aws_iam_role_policy" "agent_runtime" {
  name   = "agent-runtime"
  role   = aws_iam_role.agent_runtime.id
  policy = data.aws_iam_policy_document.agent_runtime.json
}

# ---- the runtime

resource "aws_bedrockagentcore_agent_runtime" "agent" {
  agent_runtime_name = var.agent_runtime_name
  description        = "PipelineMedic agent: reads a failed PR and proposes a fix. It cannot write anywhere but its own ledger."
  role_arn           = aws_iam_role.agent_runtime.arn

  agent_runtime_artifact {
    container_configuration {
      # The digest, not a tag: what runs is exactly what the workflow scanned
      container_uri = "${aws_ecr_repository.agent.repository_url}@${var.agent_image_digest}"
    }
  }

  # The model (Groq) and GitHub are on the public internet; no VPC, no NAT gateway
  network_configuration {
    network_mode = "PUBLIC"
  }

  protocol_configuration {
    server_protocol = "HTTP"
  }

  lifecycle_configuration {
    idle_runtime_session_timeout = var.session_idle_seconds
    max_lifetime                 = var.session_max_seconds
  }

  # Settings, not secrets: the key is read from Secrets Manager when the container starts
  environment_variables = {
    LEDGER_BUCKET  = aws_s3_bucket.runtime.id
    GROQ_SECRET_ID = aws_secretsmanager_secret.groq_api_key.name
    GROQ_MODEL     = var.groq_model
    LLM_PROVIDER   = "groq"
    AWS_REGION     = var.region
  }

  depends_on = [aws_iam_role_policy.agent_runtime]
}

# AgentCore writes to /aws/bedrock-agentcore/runtimes/<runtime id>-<endpoint name>.
# Making the group ourselves is what gives it a retention; check after the first call
# that the logs land here (the docs do not print the pattern)
# trivy:ignore:AVD-AWS-0017:exp:2027-06-10 AWS-owned encryption instead of a customer key ($1 a month); the logs hold no secret values (D60)
resource "aws_cloudwatch_log_group" "agent" {
  name              = "/aws/bedrock-agentcore/runtimes/${aws_bedrockagentcore_agent_runtime.agent.agent_runtime_id}-DEFAULT"
  retention_in_days = var.log_retention_days
}

# AgentCore requires MMDSv2 (its metadata service, like EC2's IMDSv2), and the API can
# only set it by updating a runtime that exists: the provider has no argument for it
# (checked on 6.75.0, the newest). This runs the update again whenever the runtime
# changes; the script does nothing if it is already on
resource "terraform_data" "mmds_v2" {
  triggers_replace = [
    aws_bedrockagentcore_agent_runtime.agent.agent_runtime_id,
    aws_bedrockagentcore_agent_runtime.agent.agent_runtime_version,
  ]

  provisioner "local-exec" {
    working_dir = "${path.module}/../../.."
    command     = "uv run --python 3.12 --all-packages python infra/scripts/enable_mmds_v2.py ${aws_bedrockagentcore_agent_runtime.agent.agent_runtime_id} ${var.region}"
  }
}
