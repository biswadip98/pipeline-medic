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
        "repo:${var.github_repo}:ref:refs/heads/main",
        "repo:${var.github_repo}:environment:${var.github_environment}",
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
