# Terraform (M8-2)

Terraform is a tool where you describe cloud things in files ("a bucket", "a secret") and
it creates exactly those things. `terraform plan` only *shows* what would change.
`terraform apply` really does it. **Both stacks were applied by hand on 15 Dec 2026 (D58).**

There are two separate stacks, because the first one has to exist before the second can
store its notes:

| Folder | What it makes | Destroy it with the demo? |
|---|---|---|
| `bootstrap/` | One S3 bucket that keeps Terraform's *state* (its notes about what it built) | **No.** The notes must outlive the demo |
| `main/` | The demo's parts: GitHub login role, image repository, runtime bucket, Groq key secret | Yes: `terraform destroy` removes all of it |

## What `main/` makes

- **GitHub OIDC provider and the role `pipeline-medic-github-deploy`.** GitHub Actions proves who
  it is and gets a 1-hour AWS login, so no access key is stored in GitHub. Only
  `biswadip98/pipeline-medic` on `main`, or a job in the GitHub environment `aws-demo`, may use it
  (a pull request or a fork cannot). The role can push images to one repository and do nothing else.
- **ECR repository `pipeline-medic`.** Scans every image on push, tags cannot be overwritten, only the
  last 3 images are kept.
- **S3 bucket `pipeline-medic-runtime-<account>`.** For the audit log (`audit/`) and the model call
  cap's ledger (`ledger/`). Private, encrypted, everything is deleted after 7 days.
- **Secrets Manager secret `pipeline-medic/groq-api-key`.** Created **empty**. Deleted at once on destroy.

Everything that can be tagged has `project=pipeline-medic`.

## Checks (no AWS login needed)

```
make tf-check   # format, validate, tflint
make tf-scan    # trivy: HIGH and CRITICAL misconfigurations fail
```

CI runs both on every pull request (job `terraform`). CI cannot touch AWS.

## The agent runtime (M8-3b, D60)

`main/agentcore.tf` makes the AgentCore runtime, the role it runs as and its log group (kept 1 day). The
runtime is pinned to an image **digest**, so there is a fixed order:

```
# 1. GitHub: Actions tab, "deploy-agent", Run workflow (branch main), approve it. It prints the digest.
# 2. Apply with that digest (needs uv and your AWS login: a step turns on MMDSv2)
export AWS_PROFILE=pipeline-medic
cd infra/terraform/main
terraform plan  -var agent_image_digest=sha256:<digest>
terraform apply -var agent_image_digest=sha256:<digest>
# 3. In .env:  AGENT_MODE=agentcore   AGENTCORE_RUNTIME_ARN=$(terraform output -raw agent_runtime_arn)
```

A new image means a new digest and another `apply`. `terraform destroy` removes the runtime, its role and its log group.

## Budget alarm

A $5 AWS budget alarm already exists. It was created by hand on 11 Dec 2026 and is not managed by Terraform, so `terraform destroy` leaves it alone.

## How it was applied (by hand, from your laptop)

```
aws sso login --profile pipeline-medic
export AWS_PROFILE=pipeline-medic

# 1. the state bucket (its own state stays in a local file, which is git-ignored: keep a copy)
cd infra/terraform/bootstrap
terraform init && terraform plan && terraform apply

# 2. the demo parts
cd ../main
terraform init -backend-config="bucket=$(terraform -chdir=../bootstrap output -raw state_bucket)"
terraform plan && terraform apply

# 3. put the Groq key in yourself (it never goes through Terraform)
read -rs "GROQ?Groq key: " && echo
aws secretsmanager put-secret-value --secret-id pipeline-medic/groq-api-key \
  --secret-string "$GROQ" --region us-east-1 --query VersionId --output text
unset GROQ
```

`read -s` (zsh) types nothing on screen and keeps the key out of your shell history. Do not
paste the key into the command line itself.

To remove the demo: `cd infra/terraform/main && terraform destroy`. The `bootstrap` bucket
stays (it is protected with `prevent_destroy`); it costs well under a cent a month.
