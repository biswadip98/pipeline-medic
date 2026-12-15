"""One real diagnosis through the agent container, on this machine (M8-3a, D59).

    make agent-smoke PR=24

What is real: the container image, GitHub (read-only token), Groq. What stands in for
AWS: a moto server (S3 and Secrets Manager) on this machine. The script puts the Groq
key into the stand-in secret from your .env; it is never printed. Nothing is changed
in AWS or in GitHub.
"""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import boto3
import httpx
from agent.propose import load_settings
from agent.runtime.scrub import Scrubber
from backend.github_app import AppConfig, GitHubApp

IMAGE = "pipeline-medic-agent:dev"
STANDIN_PORT = 5555
AGENT_PORT = 18080
BUCKET = "pipeline-medic-runtime-standin"
SECRET = "pipeline-medic/groq-api-key"
# What the backend will ask GitHub for in M8-3b: no write of any kind
READ_ONLY = {"contents": "read", "actions": "read", "pull_requests": "read"}


def start_standin() -> subprocess.Popen[bytes]:
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "moto.server",
            "-H",
            "127.0.0.1",
            "-p",
            str(STANDIN_PORT),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(50):
        try:
            httpx.get(f"http://127.0.0.1:{STANDIN_PORT}/moto-api/", timeout=1)
            return process
        except httpx.HTTPError:
            time.sleep(0.2)
    process.kill()
    raise SystemExit("the AWS stand-in did not start")


def seed(groq_key: str) -> None:
    kwargs = {
        "endpoint_url": f"http://127.0.0.1:{STANDIN_PORT}",
        "region_name": "us-east-1",
        "aws_access_key_id": "standin",
        "aws_secret_access_key": "standin",
    }
    boto3.client("s3", **kwargs).create_bucket(Bucket=BUCKET)
    boto3.client("secretsmanager", **kwargs).create_secret(
        Name=SECRET, SecretString=groq_key
    )


def read_only_token(settings: dict[str, str | None]) -> str:
    token = GitHubApp(AppConfig.from_settings(settings), permissions=READ_ONLY).token()
    # GitHub adds "metadata: read" to every token; anything else must be what we asked
    extra = {k: v for k, v in token.permissions.items() if k != "metadata"}
    if extra != READ_ONLY or token.permissions.get("metadata", "read") != "read":
        raise SystemExit(f"the token is not read-only: {token.permissions}")
    return token.value


def start_container(model: str) -> str:
    env = {
        "LEDGER_BUCKET": BUCKET,
        "AWS_ENDPOINT_URL": f"http://host.docker.internal:{STANDIN_PORT}",
        "AWS_ACCESS_KEY_ID": "standin",
        "AWS_SECRET_ACCESS_KEY": "standin",
        "AWS_REGION": "us-east-1",
        "EGRESS_EXTRA_HOSTS": "host.docker.internal",
        "GROQ_MODEL": model,
    }
    command = ["docker", "run", "-d", "--rm", "--platform", "linux/arm64"]
    command += ["--add-host", "host.docker.internal:host-gateway"]
    command += ["-p", f"127.0.0.1:{AGENT_PORT}:8080"]
    for name, value in env.items():
        command += ["-e", f"{name}={value}"]
    return subprocess.run(
        [*command, IMAGE], check=True, capture_output=True, text=True
    ).stdout.strip()


def wait_for_ping() -> None:
    for _ in range(90):
        try:
            if httpx.get(f"http://127.0.0.1:{AGENT_PORT}/ping", timeout=2).is_success:
                return
        except httpx.HTTPError:
            pass
        time.sleep(1)
    raise SystemExit("the container did not become healthy")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pr", type=int, required=True)
    args = parser.parse_args()
    settings = load_settings()
    key = (settings.get("GROQ_API_KEY") or "").strip()
    model = (settings.get("GROQ_MODEL") or "").strip()
    if not key or not model:
        raise SystemExit("set GROQ_API_KEY and GROQ_MODEL in .env first")
    token = read_only_token(settings)
    scrub = Scrubber(key, token)
    standin, container = start_standin(), ""
    try:
        seed(key)
        container = start_container(model)
        wait_for_ping()
        body = {"pr_number": args.pr, "github_token": token, "past_incidents": []}
        reply = httpx.post(
            f"http://127.0.0.1:{AGENT_PORT}/invocations", json=body, timeout=300
        )
        print(f"HTTP {reply.status_code}")
        if not reply.is_success:
            print(scrub(reply.text))
        result = reply.json().get("result") or reply.json()
        print(scrub(json.dumps(summary(result), indent=2)))
        ledger = (
            boto3.client(
                "s3",
                endpoint_url=f"http://127.0.0.1:{STANDIN_PORT}",
                region_name="us-east-1",
                aws_access_key_id="standin",
                aws_secret_access_key="standin",
            )
            .get_object(Bucket=BUCKET, Key="ledger/model-calls.jsonl")["Body"]
            .read()
        )
        print(f"Ledger lines in the stand-in S3: {len(ledger.decode().splitlines())}")
        print(f"Key or token in the answer: {key in reply.text or token in reply.text}")
        logs = subprocess.run(
            ["docker", "logs", container], capture_output=True, text=True, check=False
        )
        seen = key in logs.stdout + logs.stderr or token in logs.stdout + logs.stderr
        print(f"Key or token in the container logs: {seen}")
        if not reply.is_success:
            print(scrub("\n".join((logs.stdout + logs.stderr).splitlines()[-12:])))
    finally:
        if container:
            subprocess.run(["docker", "stop", "-t", "2", container], check=False)
        standin.kill()


def summary(result: dict[str, object]) -> dict[str, object]:
    proposal = result.get("proposal") or {}
    assert isinstance(proposal, dict)
    return {
        "pr": result.get("pr"),
        "outcome": result.get("outcome"),
        "runbook_id": result.get("runbook_id"),
        "reason": result.get("reason"),
        "files_changed": proposal.get("files_changed"),
        "confidence": proposal.get("confidence"),
        "model_calls": len(result.get("model_calls") or []),  # type: ignore[arg-type]
    }


if __name__ == "__main__":
    os.chdir(Path(__file__).resolve().parents[2])
    main()
