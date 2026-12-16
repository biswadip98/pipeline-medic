"""The MMDSv2 script (D60), with a stub client: no AWS."""

import importlib.util
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

PATH = Path(__file__).resolve().parents[2] / "infra" / "scripts" / "enable_mmds_v2.py"
spec = importlib.util.spec_from_file_location("enable_mmds_v2", PATH)
assert spec and spec.loader
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)

UPDATE_FIELDS = {
    "agentRuntimeId", "agentRuntimeArtifact", "roleArn", "networkConfiguration",
    "protocolConfiguration", "environmentVariables", "lifecycleConfiguration",
    "metadataConfiguration", "description",
}  # fmt: skip
CURRENT = {
    "agentRuntimeId": "rt-1",
    "agentRuntimeArn": "arn:aws:bedrock-agentcore:us-east-1:1:runtime/rt-1",
    "agentRuntimeVersion": "1",
    "status": "READY",
    "roleArn": "arn:aws:iam::1:role/r",
    "agentRuntimeArtifact": {"containerConfiguration": {"containerUri": "x@sha256:1"}},
    "networkConfiguration": {"networkMode": "PUBLIC"},
    "environmentVariables": {"A": "b"},
    "lifecycleConfiguration": None,
    "createdAt": "now",
}


class Stub:
    def __init__(self, runtime: dict[str, Any], statuses: list[str] | None = None):
        self.runtime = dict(runtime)
        self.statuses = statuses or []
        self.updates: list[dict[str, Any]] = []
        shape = SimpleNamespace(members={k: None for k in UPDATE_FIELDS})
        operation = SimpleNamespace(input_shape=shape)
        model = SimpleNamespace(operation_model=lambda name: operation)
        self.meta = SimpleNamespace(service_model=model)

    def get_agent_runtime(self, agentRuntimeId: str) -> dict[str, Any]:
        status = self.statuses.pop(0) if self.statuses else self.runtime["status"]
        return {**self.runtime, "status": status}

    def update_agent_runtime(self, **arguments: Any) -> None:
        self.updates.append(arguments)
        self.runtime["metadataConfiguration"] = arguments["metadataConfiguration"]


def test_it_sends_the_current_settings_back_with_mmds_on() -> None:
    stub = Stub(CURRENT)
    assert script.enable(stub, "rt-1", sleep=lambda s: None) == "MMDSv2 is on."
    sent = stub.updates[0]
    assert sent["metadataConfiguration"] == {"requireMMDSV2": True}
    assert sent["roleArn"] == CURRENT["roleArn"]
    assert sent["agentRuntimeArtifact"] == CURRENT["agentRuntimeArtifact"]
    assert sent["environmentVariables"] == {"A": "b"}


def test_only_fields_the_update_accepts_are_sent_and_nulls_are_dropped() -> None:
    sent = script.update_arguments(CURRENT, UPDATE_FIELDS)
    assert (
        "agentRuntimeArn" not in sent
        and "status" not in sent
        and "createdAt" not in sent
    )
    assert "lifecycleConfiguration" not in sent


def test_it_does_nothing_when_mmds_is_already_on() -> None:
    stub = Stub({**CURRENT, "metadataConfiguration": {"requireMMDSV2": True}})
    assert "already on" in script.enable(stub, "rt-1", sleep=lambda s: None)
    assert stub.updates == []


def test_it_waits_for_the_runtime_to_be_ready() -> None:
    stub = Stub(CURRENT, statuses=["CREATING", "CREATING"])
    script.enable(stub, "rt-1", sleep=lambda s: None)
    assert len(stub.updates) == 1


def test_a_failed_runtime_is_not_touched() -> None:
    stub = Stub({**CURRENT, "status": "CREATE_FAILED"})
    with pytest.raises(SystemExit, match="not ready"):
        script.enable(stub, "rt-1", sleep=lambda s: None)
    assert stub.updates == []
