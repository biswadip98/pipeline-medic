"""Turn on MMDSv2 for an AgentCore runtime (D60).

AgentCore refuses to run a runtime without it (since 30 Jun 2026), CreateAgentRuntime
has no field for it and the Terraform AWS provider (6.75.0) has no argument, so it is
set by updating the runtime once it exists. An update replaces the runtime's whole
configuration, so the current one is read first and sent back unchanged.

    python infra/scripts/enable_mmds_v2.py <runtime id> <region>

Uses the caller's AWS login (the same one `terraform apply` uses). Does nothing if
MMDSv2 is already on.
"""

import sys
import time
from typing import Any

POLL_SECONDS = 5
GIVE_UP_SECONDS = 600


def already_on(runtime: dict[str, Any]) -> bool:
    return (runtime.get("metadataConfiguration") or {}).get("requireMMDSV2") is True


def update_arguments(runtime: dict[str, Any], allowed: set[str]) -> dict[str, Any]:
    """The runtime's current settings, in the shape UpdateAgentRuntime takes."""
    arguments = {k: v for k, v in runtime.items() if k in allowed and v is not None}
    arguments["metadataConfiguration"] = {"requireMMDSV2": True}
    return arguments


def wait_until_ready(client: Any, runtime_id: str, sleep: Any = time.sleep) -> str:
    waited = 0
    while waited <= GIVE_UP_SECONDS:
        status = str(client.get_agent_runtime(agentRuntimeId=runtime_id)["status"])
        if status in ("READY", "CREATE_FAILED", "UPDATE_FAILED"):
            return status
        sleep(POLL_SECONDS)
        waited += POLL_SECONDS
    return "TIMEOUT"


def enable(client: Any, runtime_id: str, sleep: Any = time.sleep) -> str:
    if wait_until_ready(client, runtime_id, sleep) != "READY":
        raise SystemExit("the runtime is not ready")
    runtime = client.get_agent_runtime(agentRuntimeId=runtime_id)
    if already_on(runtime):
        return "MMDSv2 is already on."
    allowed = set(
        client.meta.service_model.operation_model(
            "UpdateAgentRuntime"
        ).input_shape.members
    )
    client.update_agent_runtime(**update_arguments(runtime, allowed))
    if wait_until_ready(client, runtime_id, sleep) != "READY":
        raise SystemExit("the runtime did not become ready after the update")
    if not already_on(client.get_agent_runtime(agentRuntimeId=runtime_id)):
        raise SystemExit("MMDSv2 is still off after the update")
    return "MMDSv2 is on."


def main() -> None:
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    import boto3

    client = boto3.client("bedrock-agentcore-control", region_name=sys.argv[2])
    print(enable(client, sys.argv[1]))


if __name__ == "__main__":
    main()
