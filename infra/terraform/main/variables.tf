variable "region" {
  description = "AWS region for everything (Bedrock and AgentCore Runtime are both available in us-east-1, D55)"
  type        = string
  default     = "us-east-1"
}

variable "github_repo" {
  description = "The only repository whose workflows may assume the deploy role"
  type        = string
  default     = "biswadip98/pipeline-medic"

  validation {
    condition     = can(regex("^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$", var.github_repo))
    error_message = "github_repo must look like owner/name."
  }
}

# This repository has "immutable subject" turned on (see `gh api
# repos/<repo>/actions/oidc/customization/sub`), so GitHub puts numeric owner and repo ids
# in the token's `sub`. The ids cannot be reused by a renamed or re-created repository.
variable "github_sub_prefix" {
  description = "The start of the OIDC sub claim GitHub sends for this repository"
  type        = string
  default     = "repo:biswadip98@86402964/pipeline-medic@1481660818"
}

variable "github_environment" {
  description = "GitHub environment whose jobs may assume the deploy role, besides the main branch"
  type        = string
  default     = "aws-demo"
}

variable "ecr_repository_name" {
  description = "Name of the container image repository for the agent"
  type        = string
  default     = "pipeline-medic"
}

variable "retention_days" {
  description = "Days after which objects in the runtime bucket are deleted"
  type        = number
  default     = 7
}

variable "agent_image_digest" {
  description = "Digest of the agent image in ECR, as printed by the deploy-agent workflow (sha256:...). The runtime is pinned to it, never to a tag"
  type        = string

  validation {
    condition     = can(regex("^sha256:[0-9a-f]{64}$", var.agent_image_digest))
    error_message = "agent_image_digest must look like sha256: followed by 64 hex characters."
  }
}

variable "agent_runtime_name" {
  description = "Name of the AgentCore runtime (letters, digits and underscores only)"
  type        = string
  default     = "pipeline_medic_agent"

  validation {
    condition     = can(regex("^[a-zA-Z][a-zA-Z0-9_]{0,47}$", var.agent_runtime_name))
    error_message = "The runtime name must start with a letter and use only letters, digits and underscores."
  }
}

variable "groq_model" {
  description = "Groq model the agent asks (the one the evals used). Not a secret"
  type        = string
  default     = "qwen/qwen3.8-27b"
}

variable "log_retention_days" {
  description = "Days the runtime's logs are kept (1 is the lowest CloudWatch allows)"
  type        = number
  default     = 1
}

variable "session_idle_seconds" {
  description = "A session with no request for this long ends and stops costing. Every diagnosis uses a new session, so nothing is gained by keeping it (AgentCore allows 60 to 28800)"
  type        = number
  default     = 60
}

variable "session_max_seconds" {
  description = "Longest a session may live, so that a stuck diagnosis cannot bill for hours (AgentCore allows 60 to 28800; must not be below the idle time)"
  type        = number
  default     = 900
}
