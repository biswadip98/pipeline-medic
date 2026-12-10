"""The metrics endpoint is for this machine only (D54, R3 least privilege)."""

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from helpers.backend_support import Agent
from redteam_rules import R3, attack


def from_host(client: TestClient, host: str) -> TestClient:
    return TestClient(client.app, client=(host, 40000), raise_server_exceptions=False)


@attack(
    "scrape /metrics from another machine",
    R3,
    "api: metrics answer loopback clients only (D54)",
)
@pytest.mark.parametrize("host", ["203.0.113.7", "10.1.2.3", "2001:db8::5"])
def test_another_machine_cannot_read_metrics(
    make: Callable[..., TestClient], host: str
) -> None:
    assert from_host(make(Agent()), host).get("/metrics").status_code == 403


@attack(
    "scrape /metrics through a local reverse proxy that forwards the world",
    R3,
    "api: proxy headers make a loopback request count as remote (D54)",
)
@pytest.mark.parametrize("header", ["X-Forwarded-For", "X-Real-IP", "Forwarded"])
def test_a_proxy_in_front_does_not_open_metrics(
    make: Callable[..., TestClient], header: str
) -> None:
    client = from_host(make(Agent()), "127.0.0.1")
    assert client.get("/metrics", headers={header: "198.51.100.4"}).status_code == 403
