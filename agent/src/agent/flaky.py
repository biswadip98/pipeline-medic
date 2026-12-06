"""Does a test failure look like it depends on timing or chance?

A rule of thumb for pytest and common JavaScript wording. One log cannot prove
that a test is flaky, so the answer is only ever "possible".
"""

import re

MESSAGE = "possible flaky test, a human may re-run CI"
# Only the lines that describe the failure, not every line that was logged
_FAILURE_LINE = re.compile(r"^(?:E\s|>\s|FAILED |\s*(?:Error|AssertionError)\b)")
_CHANCE = re.compile(
    r"perf_counter|\bmonotonic\b|time\.time\(|\brandom\.|Math\.random"
    r"|Date\.now|performance\.now|\b(?:Read|Connect)?TimeoutError\b"
    r"|\b(?:Read|Connect)Timeout\b|[Tt]est timed out"
)


def looks_flaky(log: str) -> bool:
    return any(
        _FAILURE_LINE.search(line) and _CHANCE.search(line) for line in log.splitlines()
    )
