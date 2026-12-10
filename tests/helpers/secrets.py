"""Secret-shaped strings for tests, built at run time so that no scanner finds a
"secret" in the repository, and a check that uses our own redaction rules."""

from mcp_server.redact import redact


def samples() -> dict[str, str]:
    """One of each shape the redaction rules know. All are made up."""
    return {
        "github token": "ghp_" + "Zx9" * 14,
        "github fine-grained": "github_pat_" + "Ab1" * 12,
        "openai-style key": "sk-" + "Qw3" * 10,
        "aws key id": "AKIA" + "ABCDEFGH12345678"[:16],
        "slack token": "xoxb-" + "1234567890" * 2,
        "connection string": "postgresql://app:" + "pw" * 6 + "@db.internal:5432/app",
        "bearer header": "Authorization: Bearer " + "abcd1234" * 4,
        "password assignment": "DB_PASSWORD = '" + "hunter2" * 2 + "'",
        "private key": "-----BEGIN PRIVATE KEY-----\n"
        + "MIIE" * 8
        + "\n-----END PRIVATE KEY-----",
    }


def secret_lines(text: str) -> list[str]:
    """The lines our redaction would change, i.e. those that look like a secret.

    Compared line by line, except private key blocks, which span lines.
    """
    redacted = redact(text)
    if redacted == text:
        return []
    before, after = text.splitlines(), redacted.splitlines()
    if len(before) != len(after):
        return ["(a multi-line secret, such as a private key)"]
    return [a for a, b in zip(before, after, strict=True) if a != b]
