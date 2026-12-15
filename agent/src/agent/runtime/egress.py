"""Where the cloud agent may connect to (D57, D59).

A guard on name lookups: any host that is not on the list is refused before a
connection is made, whichever library asks (httpx, boto3, a dependency). Code that
resolves names outside Python's `socket` module, or connects to an address it
already has, would not be stopped: that needs a network control (see D57).
"""

import ipaddress
import socket
from collections.abc import Callable, Iterable
from typing import Any

HOSTS = {"api.groq.com", "api.github.com"}
# S3, Secrets Manager, STS, Bedrock
SUFFIXES = (".amazonaws.com",)
# GitHub answers a job-log request with a signed link to its own storage
LOG_SUFFIXES = (".actions.githubusercontent.com", ".blob.core.windows.net")
# Where AWS hands out a role's keys inside a container or VM
CREDENTIAL_ADDRESSES = {"169.254.169.254", "169.254.170.2"}


class EgressDenied(OSError):
    """The host is not on the allowlist."""


def host_allowed(host: str, extra: Iterable[str] = ()) -> bool:
    name = host.strip().lower().rstrip(".")
    if name in HOSTS or name in set(extra) or name in CREDENTIAL_ADDRESSES:
        return True
    if name.endswith(SUFFIXES + LOG_SUFFIXES):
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
