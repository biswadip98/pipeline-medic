output "github_deploy_role_arn" {
  description = "Role for GitHub Actions to assume (aws-actions/configure-aws-credentials)"
  value       = aws_iam_role.github_deploy.arn
}

output "ecr_repository_url" {
  description = "Where the agent image is pushed"
  value       = aws_ecr_repository.agent.repository_url
}

output "runtime_bucket" {
  description = "Bucket for the audit log (audit/) and the call-cap ledger (ledger/)"
  value       = aws_s3_bucket.runtime.id
}

output "groq_secret_arn" {
  description = "ARN of the (empty until you fill it) Groq key secret"
  value       = aws_secretsmanager_secret.groq_api_key.arn
}

output "agent_runtime_arn" {
  description = "What the backend calls (AGENTCORE_RUNTIME_ARN)"
  value       = aws_bedrockagentcore_agent_runtime.agent.agent_runtime_arn
}

output "agent_runtime_id" {
  description = "The runtime's id"
  value       = aws_bedrockagentcore_agent_runtime.agent.agent_runtime_id
}

output "agent_runtime_role_arn" {
  description = "The role the agent container runs as"
  value       = aws_iam_role.agent_runtime.arn
}

output "agent_log_group" {
  description = "Where the agent's logs go (kept 1 day)"
  value       = aws_cloudwatch_log_group.agent.name
}
