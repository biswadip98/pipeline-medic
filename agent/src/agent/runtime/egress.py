"""Where the cloud agent may connect to (D57, D59, D60).

A guard on name lookups: any host that is not on the list is refused before a
connection is made, whichever library asks (httpx, boto3, a dependency). Code that
resolves names outside Python's `socket` module, or connects to an address it
already has, would not be stopped: that needs a network control (see D57).
"""

import ipaddress
import socket
from collections.abc import Callable, Iterable, Mapping
from typing import Any
from urllib.parse import urlsplit

HOSTS = {"api.groq.com", "api.github.com"}
# GitHub answers a job-log request with a signed link to its own storage
LOG_SUFFIXES = (".actions.githubusercontent.com", ".blob.core.windows.net")
# AgentCore gives the role's keys through the microVM metadata service, which works
# like EC2's (AWS docs). The docs do not print its address; this is Firecracker's
# default and the one boto3 asks. The AWS hosts are not listed here: the app names
# the exact ones it uses (aws_hosts), so no other *.amazonaws.com is reachable
METADATA_ADDRESS = "169.254.169.254"


def aws_hosts(region: str, bucket: str, *, bedrock: bool = False) -> set[str]:
    """The exact AWS endpoints the runtime uses: Secrets Manager and one S3 bucket."""
    hosts = {
        f"secretsmanager.{region}.amazonaws.com",
        f"s3.{region}.amazonaws.com",
        f"{bucket}.s3.{region}.amazonaws.com",
    }
    if region == "us-east-1":  # botocore's older name for the same S3 endpoint
        hosts |= {"s3.amazonaws.com", f"{bucket}.s3.amazonaws.com"}
    if bedrock:
        hosts.add(f"bedrock-runtime.{region}.amazonaws.com")
    return hosts


def credential_hosts(env: Mapping[str, str]) -> set[str]:
    """Where this platform says the role's keys are, if it says so in a variable.

    Read from the environment the platform sets, never from a request.
    """
    hosts = set()
    if env.get("AWS_CONTAINER_CREDENTIALS_RELATIVE_URI"):
        hosts.add("169.254.170.2")
    full = env.get("AWS_CONTAINER_CREDENTIALS_FULL_URI", "")
    if full and (host := urlsplit(full).hostname):
        hosts.add(host)
    return hosts


class EgressDenied(OSError):
    """The host is not on the allowlist."""


def host_allowed(host: str, extra: Iterable[str] = ()) -> bool:
    name = host.strip().lower().rstrip(".")
    if name in HOSTS or name in set(extra) or name == METADATA_ADDRESS:
        return True
    if name.endswith(LOG_SUFFIXES):
        return True
    if name == "localhost":
        return True
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        return False
    return address.is_loopback or address.is_unspecified


def install(extra_hosts: Iterable[str] = ()) -> Callable[[], None]:
    """Guard every name lookup in this process. Returns a function that undoes it."""
    original = socket.getaddrinfo
    extra = frozenset(h.strip().lower() for h in extra_hosts if h.strip())

    def guarded(host: Any, *args: Any, **kwargs: Any) -> Any:
        if host is not None:
            text = host.decode() if isinstance(host, bytes) else str(host)
            if not host_allowed(text, extra):
                raise EgressDenied(f"connection to {text} is not allowed")
        return original(host, *args, **kwargs)

    socket.getaddrinfo = guarded  # type: ignore[assignment]

    def restore() -> None:
        socket.getaddrinfo = original

    return restore
