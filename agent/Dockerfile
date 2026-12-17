# The agent as an AWS AgentCore Runtime container (M8-3a, D59).
# Build from the repository root, for ARM64 (the AgentCore default):
#   docker buildx build --platform linux/arm64 -f agent/Dockerfile -t pipeline-medic-agent .
# Nothing secret goes in: the Groq key is read from Secrets Manager when it starts.

FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.9@sha256:77280f2f771df71f90786c314fe1bbc1e023feac652969bbf139c280babf2eb7 /uv /usr/local/bin/uv
WORKDIR /src
# The exact versions in uv.lock, with their hashes, and no mem0 (the backend sends the
# hints). Only the manifests are needed to read the lock
COPY pyproject.toml uv.lock ./
COPY agent/pyproject.toml agent/
COPY backend/pyproject.toml backend/
COPY chaos-lab/pyproject.toml chaos-lab/
COPY evals/pyproject.toml evals/
COPY mcp_server/pyproject.toml mcp_server/
RUN uv export --frozen --package agent --no-dev --no-emit-workspace --format requirements-txt > /tmp/requirements.txt \
 && uv venv /opt/venv \
 && uv pip install --python /opt/venv/bin/python --require-hashes --no-deps --compile-bytecode -r /tmp/requirements.txt

FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
# git: the guardrail checks every proposed diff with `git apply --check`.
# The pinned base has packages with fixed HIGH findings (trivy): OpenSSL, and shadow-utils
# (login.defs, passwd: CVE-2026-150246). Take the fixed packages. Drop the upgrade when a
# newer base digest already has them
RUN apt-get update \
 && apt-get install -y --no-install-recommends git \
 && apt-get install -y --no-install-recommends --only-upgrade \
    libssl3t64 openssl openssl-provider-legacy login.defs passwd \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin agent \
 && mkdir -p /app /srv/shoplite \
 && chown agent /app
COPY --from=build /opt/venv /opt/venv
# The folder layout stays as in the repository: the code finds runbooks/ next to itself
COPY --chown=agent agent/src /app/agent/src
COPY --chown=agent mcp_server/src /app/mcp_server/src
COPY --chown=agent runbooks /app/runbooks
ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONPATH=/app/agent/src:/app/mcp_server/src \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    AGENT_RUNTIME=cloud \
    TRACING=off \
    SHOPLITE_DIR=/srv/shoplite \
    LLM_PROVIDER=groq \
    HF_HOME=/app/.cache/hf \
    AWS_METADATA_SERVICE_TIMEOUT=5 \
    AWS_METADATA_SERVICE_NUM_ATTEMPTS=3
USER agent
WORKDIR /app
# The model and the runbook index are made now, so that nothing is downloaded when the
# container starts (and the guard in code would refuse the download anyway)
RUN python -m agent.runtime.index
ENV HF_HUB_OFFLINE=1
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s --start-period=20s \
  CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8080/ping', timeout=2)"]
CMD ["python", "-m", "agent.runtime"]
