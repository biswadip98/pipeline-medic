# Rebuild the AWS demo from zero (and tear it down again)

State on 18 Dec 2026: the `main` stack was destroyed (17 resources). The `bootstrap` stack
(the Terraform state bucket) and the $5 budget alarm are still there. Everything below
assumes that. Cost while the demo runs: about $0 an hour with no session, about $0.05 an hour
while one runs (D58).

You need: the AWS SSO profile `pipeline-medic`, Terraform 1.11 or newer, `uv`, `gh`, and your
Groq key at hand (it is never stored in the repo).

## 1. Log in

```
aws sso login --profile pipeline-medic
export AWS_PROFILE=pipeline-medic
aws sts get-caller-identity --query Arn --output text     # should print your SSO role
```

## 2. Create the parts that do not need an image

The runtime needs an image, and the image needs the repository and the GitHub login role. So the
first apply is limited to those parts with `-target`. The digest is a required variable, so a
placeholder is given; the runtime is not part of this apply, so it is never used.

```
cd infra/terraform/main
terraform init -backend-config="bucket=$(terraform -chdir=../bootstrap output -raw state_bucket)"
PLACEHOLDER=sha256:0000000000000000000000000000000000000000000000000000000000000000
TARGETS="-target=aws_ecr_repository.agent -target=aws_ecr_lifecycle_policy.agent
  -target=aws_iam_openid_connect_provider.github -target=aws_iam_role.github_deploy
  -target=aws_iam_role_policy.github_deploy -target=aws_s3_bucket.runtime
  -target=aws_secretsmanager_secret.groq_api_key"
terraform plan  -var agent_image_digest=$PLACEHOLDER ${=TARGETS}   # read it: adds only
terraform apply -var agent_image_digest=$PLACEHOLDER ${=TARGETS}
```

If `terraform init` cannot find the state bucket, the bootstrap stack is missing: run
`terraform init && terraform apply` in `infra/terraform/bootstrap` first (its own state is a local,
git-ignored file).

## 3. Put the Groq key back

It never goes through Terraform or the command line.

```
read -rs "GROQ?Groq key: " && echo
aws secretsmanager put-secret-value --secret-id pipeline-medic/groq-api-key \
  --secret-string "$GROQ" --region us-east-1 --query VersionId --output text
unset GROQ
```

If AWS says the secret is scheduled for deletion, it was destroyed with a recovery window; wait or
restore it with `aws secretsmanager restore-secret --secret-id pipeline-medic/groq-api-key`.

## 4. Build and push the image

The GitHub environment `aws-demo` and its reviewer live in GitHub, not in Terraform, so they
are still there.

```
gh workflow run deploy-agent --ref main
gh run watch                       # approve the run in the GitHub UI when it waits for review
```

The job builds the ARM64 image, scans it with trivy, logs in to AWS by OIDC and pushes it. Read
the digest it prints (`sha256:` and 64 hex characters). If the OIDC login fails, check that the
role name is still `pipeline-medic-github-deploy` (the workflow has its ARN).

## 5. Create the runtime, pinned to that digest

```
cd infra/terraform/main
DIGEST=sha256:<digest from step 4>
terraform plan  -var agent_image_digest=$DIGEST
# expect adds only (10): the runtime, its role and policy, its log group, the MMDSv2 step,
# and the runtime bucket's settings (policy, encryption, lifecycle, ownership, public access block)
terraform apply -var agent_image_digest=$DIGEST
```

The apply takes a few minutes for the runtime. If it fails with `ResourceAlreadyExists` for the log
group, import it and apply again:
`terraform import aws_cloudwatch_log_group.agent <log group name from the error>`.

## 6. Point the backend at it

In `.env` (never commit it):

```
AGENT_MODE=agentcore
AGENTCORE_RUNTIME_ARN=<terraform output -raw agent_runtime_arn, run in infra/terraform/main>
```

Restart `make api`. Then report one incident in the dashboard and read the first lines of the
runtime log group (`terraform output -raw agent_log_group`).

## Tear it down again

```
export AWS_PROFILE=pipeline-medic
cd infra/terraform/main
DIGEST=sha256:<any valid digest, for example the last one>
terraform plan -destroy -var agent_image_digest=$DIGEST -out=/tmp/destroy.tfplan
# expect: 0 to add, 0 to change, 17 to destroy; no state bucket in the list
terraform apply /tmp/destroy.tfplan
```

Before it: copy anything you want from the runtime bucket (`ledger/`, `audit/`); the bucket and
the ECR images are deleted with the stack, and the secret is deleted at once. Afterwards set
`AGENT_MODE=local` in `.env` and restart `make api`. The `bootstrap` stack is protected with
`prevent_destroy` and stays; it costs well under a cent a month.
