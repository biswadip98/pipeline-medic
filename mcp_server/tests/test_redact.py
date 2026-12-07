import pytest
from mcp_server.logs import failing_part
from mcp_server.redact import MASK, redact

# Fake secrets, built from pieces so that secret scanners ignore this file
FAKE = "Zx9" * 14
SECRET = "hunter2" + "pass"
KEY_LABEL = "PRIVATE" + " KEY"


@pytest.mark.parametrize(
    "text",
    [
        "ghp_" + FAKE,
        "ghs_" + FAKE,
        "github_pat_" + FAKE,
        "sk-or-v1-" + FAKE,
        "AKIA" + "ABCD1234" * 2,
        "xoxb-" + FAKE,
        "AIza" + FAKE,
        "npm_" + FAKE,
        "eyJhbGciOi." + "eyJzdWIiOi." + FAKE,
    ],
)
def test_known_token_shapes(text: str) -> None:
    assert redact(f"using {text} now") == f"using {MASK} now"


@pytest.mark.parametrize(
    "text",
    [
        f"PASSWORD={SECRET}",
        f"db_password: {SECRET}",
        f'"api_key": "{SECRET}"',
        f"client_secret = '{SECRET} with spaces'",
        f'password: str = "{SECRET}"',
        f"AWS_SECRET_ACCESS_KEY={SECRET}",
        f"STRIPE_KEY={SECRET}",
        f"GET /x?access_token={SECRET}&page=2",
        f"login --password {SECRET}",
        f"Authorization: Bearer {SECRET}",
        f"Authorization: Basic {SECRET}",
        f'os.getenv("DB_PASSWORD", "{SECRET}")',
        f'process.env.API_TOKEN ?? "{SECRET}"',
        f"DATABASE_URL=postgresql+psycopg://app:{SECRET}@db:5432/shop",
        f"redis://:{SECRET}@cache:6379",
        f"mongodb+srv://u:{SECRET}@host/db",
        f"jdbc:postgresql://db/shop?password={SECRET}",
        f"git clone https://user:{SECRET}@example.invalid/r.git",
        f"Server=db;Pwd={SECRET};",
    ],
)
def test_passwords_keys_and_connection_strings(text: str) -> None:
    result = redact(text)
    assert SECRET not in result and MASK in result
    assert redact(result) == result


@pytest.mark.parametrize("end", [f"\n-----END RSA {KEY_LABEL}-----", ""])
def test_private_key_blocks(end: str) -> None:
    key = f"-----BEGIN RSA {KEY_LABEL}-----\n{FAKE}{end}"
    assert redact(f"before\n{key}") == f"before\n{MASK}"


@pytest.mark.parametrize(
    "text",
    [
        "KeyError: 'ORDER_CURRENCY'",
        "GITHUB_TOKEN Permissions",
        "token: ***",
        "token: ${{ secrets.GITHUB_TOKEN }}",
        "password = None",
        'token = os.environ["API_TOKEN"]',
        'key = os.getenv("API_KEY")',
        "const apiKey = process.env.API_KEY",
        "FROM python:3.12-slim",
        "https://github.com/biswadip98/shoplite",
        '"integrity": "sha512-9LuDpWdYctrQlQ3ej1Ilgi7gknpsTRnPoLP8DpCHqHIJw==",',
    ],
)
def test_ordinary_text_is_left_alone(text: str) -> None:
    assert redact(text) == text


def test_a_key_cut_by_the_log_window_stays_hidden() -> None:
    # BEGIN is far above the part that is kept, the key body is inside it
    log = "\n".join(
        [f"-----BEGIN {KEY_LABEL}-----"]
        + [FAKE] * 100
        + [f"-----END {KEY_LABEL}-----", "##[group]Run x", "##[error]boom"]
    )
    assert FAKE not in failing_part(log)


def test_a_secret_split_by_invisible_characters_is_still_redacted() -> None:
    token = "ghp_" + "Zx9" * 14
    for hidden in ("\u200b", "\u202e", "\ufeff", "\U000e0041"):
        assert redact(f"t {token[:6]}{hidden}{token[6:]}") == "t [REDACTED]"
    # Invisible characters are removed from plain text too
    assert redact("a\u200bb\u202ec") == "abc"


def test_one_very_long_line_does_not_stall_redaction() -> None:
    import time

    started = time.monotonic()
    for line in ("a" * 100_000, "x_" * 50_000, "=" * 100_000):
        redact(line)
    assert time.monotonic() - started < 5


def test_a_secret_with_a_long_name_prefix_is_still_redacted() -> None:
    assert redact("MY_SERVICE_DATABASE_PASSWORD=hunter2hunter2") == (
        "MY_SERVICE_DATABASE_PASSWORD=[REDACTED]"
    )


def test_a_huge_log_is_cut_from_the_front_and_the_end_is_kept() -> None:
    log = "old line\n" * 500_000 + "##[error]the real failure\n"
    part = failing_part(log)
    assert "the real failure" in part and len(part) < 400_000
