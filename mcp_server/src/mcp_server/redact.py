"""Hide secrets in text before the model or the audit log sees it.

Pattern based: it catches known token shapes and values with a telling name.
It cannot recognise every possible secret.
"""

import re

MASK = "[REDACTED]"

# Characters that show nothing but can split a secret so that no pattern matches it
# (zero-width, bidi controls, BOM, soft hyphen, "tag" characters). They are removed
# first, so the model never sees them either: they are also a way to hide instructions.
_INVISIBLE = re.compile(
    "[\u00ad\u180e\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff\U000e0000-\U000e007f]"
)
# A name longer than this is not a name. The limit also keeps matching linear: an
# unbounded lazy prefix made one long line cost time with the square of its length.
_MAX_NAME_PREFIX = 80

_NAME = (
    rf"[\w.-]{{0,{_MAX_NAME_PREFIX}}}?(?:password|passwd|passphrase|secret|token|credential|api[_-]?key"
    r"|access[_-]?key|private[_-]?key|account[_-]?key|connection[_-]?string"
    r"|database[_-]?url|_key"
    # Short enough to turn up inside checksums, so it must stand alone
    r"|(?<![a-z0-9])pwd(?![a-z0-9]))[\w.-]*"
)
_QUOTED = r""""(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'"""
_VALUE = rf"""{_QUOTED}|[^\s"',;&]+"""

# Token shapes that give themselves away wherever they appear
_SHAPES = [
    re.compile(
        r"-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----.*?"
        r"(?:-----END [A-Z ]*PRIVATE KEY(?: BLOCK)?-----|\Z)",
        re.DOTALL,
    ),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"\bgithub_pat_\w{20,}"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\bAIza[\w-]{30,}"),
    re.compile(r"\bnpm_[A-Za-z0-9]{30,}"),
    re.compile(r"\bpypi-[\w-]{30,}"),
    re.compile(r"\beyJ[\w-]+\.[\w-]+\.[\w-]+"),
    # Database and queue connection strings, whole
    re.compile(
        r"\b(?:postgres(?:ql)?|mysql|mariadb|mongodb|rediss?|amqps?|mssql|jdbc:[a-z]+)"
        r"""(?:\+\w+)?://[^\s"'<>]+""",
        re.IGNORECASE,
    ),
]

# Each keeps group 1 (the label) and hides what follows
_LABELLED = [
    # user:password@ inside any other URL
    re.compile(r"""\b([a-z][a-z0-9+.-]*://)[^\s/"'<>]+(?=@)""", re.IGNORECASE),
    re.compile(r"\b(bearer\s+)[\w.~+/=-]{8,}", re.IGNORECASE),
    re.compile(r"(authorization:\s*(?:basic|token)\s+)[\w.~+/=-]+", re.IGNORECASE),
    re.compile(r"(--(?:password|token|secret|api-key)\s+)[^\s-]\S*", re.IGNORECASE),
    # A default value written next to a secret's name, in Python or TypeScript
    re.compile(
        rf"""((?:getenv|environ\.get)\(\s*["']{_NAME}["']\s*,\s*)(?:{_QUOTED})""",
        re.IGNORECASE,
    ),
    re.compile(
        rf"(process\.env\.{_NAME}\s*(?:\?\?|\|\|)\s*)(?:{_QUOTED})", re.IGNORECASE
    ),
]

_ASSIGNMENT = re.compile(
    rf"""({_NAME}["']?(?:\s*:\s*(?:str|string|bytes))?\s*"""
    rf"""(?:===?|!==?|=>|:=|=|:(?!:))\s*)({_VALUE})""",
    re.IGNORECASE,
)

# Values that only point at a secret, or are not one. Needed to read code.
_HARMLESS = re.compile(
    r"|\*+|\[REDACTED\]|none|null|true|false|undefined|str|string"
    r"|\$\{\{.*|\$\{?\w+\}?|process\.env\.\w+|os\.environ\[|os\.(?:getenv|environ\.get)\(",
    re.IGNORECASE,
)


def _assignment(match: re.Match[str]) -> str:
    label, value = match.groups()
    quote = value[0] if value[0] in "\"'" else ""
    inner = value[1:-1] if quote else value
    if _HARMLESS.fullmatch(inner):
        return match.group(0)
    return f"{label}{quote}{MASK}{quote}"


def strip_invisible(text: str) -> str:
    return _INVISIBLE.sub("", text)


def redact_key_blocks(text: str) -> str:
    """Only the private key blocks, which span lines. Cheap enough to run on a whole
    log, so that cutting the log afterwards cannot split one."""
    return _SHAPES[0].sub(MASK, text)


def redact(text: str) -> str:
    text = strip_invisible(text)
    for shape in _SHAPES:
        text = shape.sub(MASK, text)
    for labelled in _LABELLED:
        text = labelled.sub(rf"\g<1>{MASK}", text)
    return _ASSIGNMENT.sub(_assignment, text)
