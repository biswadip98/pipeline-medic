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
