"""Guards for the Terraform code (M8-2, D58). They read the files as text, so they
need neither Terraform nor AWS; CI's `terraform` job does the real validation."""

import re

import pytest
from mcp_server.access import PROJECT_ROOT

TF = PROJECT_ROOT / "infra" / "terraform"
STACKS = ("bootstrap", "main")


def read(*parts: str) -> str:
    return (TF.joinpath(*parts)).read_text(encoding="utf-8")


def all_tf(stack: str) -> str:
    return "\n".join(
        p.read_text(encoding="utf-8") for p in sorted((TF / stack).glob("*.tf"))
    )


@pytest.mark.parametrize("stack", STACKS)
def test_every_resource_is_tagged_with_the_project(stack: str) -> None:
    assert re.search(
        r'default_tags\s*\{\s*tags\s*=\s*\{\s*project\s*=\s*"pipeline-medic"',
        all_tf(stack),
    )


@pytest.mark.parametrize("stack", STACKS)
def test_every_stack_commits_its_provider_lock_file(stack: str) -> None:
    lock = (TF / stack / ".terraform.lock.hcl").read_text(encoding="utf-8")
    assert 'provider "registry.terraform.io/hashicorp/aws"' in lock and "h1:" in lock


def test_state_is_locked_with_s3_itself_not_dynamodb() -> None:
    code = all_tf("bootstrap") + all_tf("main")
    without_comments = re.sub(r"(?m)#.*$", "", code)
    assert "use_lockfile = true" in read("main", "versions.tf")
    assert "dynamodb" not in without_comments.lower()


@pytest.mark.parametrize(
    ("stack", "name"), [("bootstrap", "state"), ("main", "runtime")]
)
def test_buckets_are_private_encrypted_and_tls_only(stack: str, name: str) -> None:
    code = all_tf(stack)
    block = re.search(
        rf'resource "aws_s3_bucket_public_access_block" "{name}" \{{(.*?)\n\}}',
        code,
        re.DOTALL,
    )
    assert block and block.group(1).count("= true") == 4
    assert (
        f'resource "aws_s3_bucket_server_side_encryption_configuration" "{name}"'
        in code
    )
    assert "aws:SecureTransport" in code


def test_state_bucket_is_versioned_and_cannot_be_destroyed_by_accident() -> None:
    code = all_tf("bootstrap")
    assert 'status = "Enabled"' in code and "prevent_destroy = true" in code


def test_runtime_bucket_deletes_everything_after_seven_days() -> None:
    assert re.search(
        r'variable "retention_days".*?default\s*=\s*7\b',
        read("main", "variables.tf"),
        re.DOTALL,
    )
    assert "days = var.retention_days" in read("main", "storage.tf")


def test_github_can_only_be_trusted_from_main_or_the_demo_environment() -> None:
    code = read("main", "github_oidc.tf")
    subs = re.search(r':sub"\s*\n\s*values\s*=\s*\[(.*?)\]', code, re.DOTALL)
    assert subs
    values = re.findall(r'"([^"]+)"', subs.group(1))
    assert values == [
        "${var.github_sub_prefix}:ref:refs/heads/main",
        "${var.github_sub_prefix}:environment:${var.github_environment}",
    ]
    assert "StringLike" not in code and "*" not in "".join(values)
    assert 'values   = ["sts.amazonaws.com"]' in code


def test_the_deploy_role_can_only_push_images() -> None:
    code = read("main", "github_oidc.tf")
    actions = set(re.findall(r'"([a-z0-9]+:[A-Za-z*]+)"', code))
    assert {a.split(":")[0] for a in actions} == {"ecr", "sts"}
    assert not any("*" in a for a in actions)
    # Everything except the login call is limited to the one repository
    assert code.count("resources = [aws_ecr_repository.agent.arn]") == 1


def test_ecr_is_immutable_scanned_and_keeps_three_images() -> None:
    code = read("main", "ecr.tf")
    assert 'image_tag_mutability = "IMMUTABLE"' in code
    assert "scan_on_push = true" in code
    assert re.search(r"countNumber\s*=\s*3\b", code)


def test_the_groq_secret_has_no_value_in_code_and_no_recovery_window() -> None:
    code = all_tf("main")
    assert "recovery_window_in_days = 0" in code
    assert "aws_secretsmanager_secret_version" not in code
    assert "secret_string" not in code.replace("--secret-string", "")


def test_ignored_trivy_findings_end_on_a_date() -> None:
    for path in TF.rglob("*.tf"):
        for line in path.read_text(encoding="utf-8").splitlines():
            if "trivy:ignore" in line:
                # `exp=` is silently ignored by trivy; only `exp:` makes it expire
                assert re.search(r":exp:\d{4}-\d{2}-\d{2}\b", line), (
                    f"{path.name}: {line}"
                )


# ---- the AgentCore runtime (M8-3b, D60)


def runtime_code() -> str:
    return re.sub(r"(?m)^\s*#.*$", "", read("main", "agentcore.tf"))


def policy_statements() -> dict[str, str]:
    code = runtime_code()
    doc = re.search(
        r'data "aws_iam_policy_document" "agent_runtime" \{(.*)\n\}\n\nresource',
        code,
        re.DOTALL,
    )
    assert doc
    return {
        m.group(1): m.group(2)
        for m in re.finditer(
            r'statement \{\s*sid\s*=\s*"(\w+)"(.*?)\n  \}', doc.group(1), re.DOTALL
        )
    }


def test_the_runtime_is_pinned_to_a_digest_never_a_tag() -> None:
    code = runtime_code()
    assert (
        '"${aws_ecr_repository.agent.repository_url}@${var.agent_image_digest}"' in code
    )
    variables = read("main", "variables.tf")
    block = re.search(
        r'variable "agent_image_digest" \{(.*?)\n\}', variables, re.DOTALL
    )
    assert block and "default" not in block.group(1) and "sha256:" in block.group(1)


def test_the_runtime_has_a_public_network_and_no_vpc() -> None:
    code = runtime_code()
    assert 'network_mode = "PUBLIC"' in code
    assert not re.search(r"\b(subnets|security_groups|vpc_id|nat_gateway)\b", code)


def test_only_agentcore_of_this_account_can_assume_the_runtime_role() -> None:
    code = runtime_code()
    assert 'identifiers = ["bedrock-agentcore.amazonaws.com"]' in code
    assert "aws:SourceAccount" in code and "aws:SourceArn" in code


def test_the_runtime_role_can_read_one_secret_and_use_only_the_ledger_prefix() -> None:
    statements = policy_statements()
    assert "aws_secretsmanager_secret.groq_api_key.arn" in statements["ReadTheGroqKey"]
    assert "secretsmanager:GetSecretValue" in statements["ReadTheGroqKey"]
    ledger = statements["UseTheCallLedger"]
    assert '"${aws_s3_bucket.runtime.arn}/ledger/*"' in ledger
    assert re.findall(r'"(s3:\w+)"', ledger) == ["s3:GetObject", "s3:PutObject"]
    assert "audit" not in ledger


def test_the_runtime_role_has_no_wildcard_actions_no_delete_and_no_iam() -> None:
    actions = re.findall(
        r'"([a-z0-9-]+:[A-Za-z*]+)"', "".join(policy_statements().values())
    )
    assert actions and not [a for a in actions if "*" in a]
    assert not [
        a for a in actions if a.startswith(("iam:", "sts:", "bedrock:", "kms:"))
    ]
    assert not [a for a in actions if re.search(r"Delete|Put(Bucket|Secret)|List", a)]
    assert "s3:ListBucket" not in "".join(policy_statements().values())


def test_the_runtime_role_can_only_pull_from_our_repository() -> None:
    pull = policy_statements()["PullTheAgentImage"]
    assert "aws_ecr_repository.agent.arn" in pull
    assert re.findall(r'"(ecr:\w+)"', pull) == [
        "ecr:BatchGetImage",
        "ecr:GetDownloadUrlForLayer",
    ]


def test_logs_are_kept_one_day_in_agentcores_own_prefix() -> None:
    code = runtime_code()
    assert "/aws/bedrock-agentcore/runtimes/" in code
    assert re.search(
        r'variable "log_retention_days" \{.*?default\s*=\s*1\b',
        read("main", "variables.tf"),
        re.DOTALL,
    )
    assert "retention_in_days = var.log_retention_days" in code
    logs = policy_statements()["WriteLogEvents"] + policy_statements()["WriteLogs"]
    assert "log-group:/aws/bedrock-agentcore/runtimes/" in logs


def test_sessions_are_short_so_that_nothing_bills_for_hours() -> None:
    variables = read("main", "variables.tf")
    idle = re.search(
        r'variable "session_idle_seconds" \{.*?default\s*=\s*(\d+)',
        variables,
        re.DOTALL,
    )
    longest = re.search(
        r'variable "session_max_seconds" \{.*?default\s*=\s*(\d+)', variables, re.DOTALL
    )
    assert idle and longest
    assert 60 <= int(idle.group(1)) <= int(longest.group(1)) <= 3600


def test_no_secret_is_in_the_runtime_settings() -> None:
    env = re.search(r"environment_variables = \{(.*?)\n  \}", runtime_code(), re.DOTALL)
    assert env
    names = re.findall(r"^\s*(\w+)\s*=", env.group(1), re.MULTILINE)
    assert not [n for n in names if re.search(r"KEY|TOKEN|PASSWORD", n)]
    assert "GROQ_SECRET_ID" in names and "GROQ_API_KEY" not in names


def test_mmds_v2_is_set_by_the_script_and_the_script_is_in_the_repo() -> None:
    assert "infra/scripts/enable_mmds_v2.py" in runtime_code()
    assert (TF.parent / "scripts" / "enable_mmds_v2.py").is_file()
