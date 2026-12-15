# Main stack (M8-2, D58): what the demo needs in AWS before anything runs. Everything
# here can be destroyed with `terraform destroy` and rebuilt. The state lives in the
# bucket made by ../bootstrap; the bucket name is given at init time:
#   terraform init -backend-config="bucket=<state_bucket output of bootstrap>"

terraform {
  required_version = ">= 1.11"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.75"
    }
  }

  backend "s3" {
    key          = "pipeline-medic/main.tfstate"
    region       = "us-east-1"
    encrypt      = true
    use_lockfile = true # a lock file in S3, so no DynamoDB table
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
  account_id = data.aws_caller_identity.current.account_id
}
