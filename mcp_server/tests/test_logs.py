from mcp_server.logs import MAX_LINES, failing_part

KEY = "PRIVATE" + " KEY"


def log(*middle: str) -> str:
    return "\n".join(
        [
            "##[group]Run ruff check",
            *middle,
            "##[error]Process completed with exit code 1.",
        ]
    )


def test_a_short_step_is_kept_whole() -> None:
    part = failing_part(log("F401 unused import", "Found 1 error"))
    assert "F401 unused import" in part and "skipped" not in part


def test_a_flood_after_the_symptoms_does_not_push_them_out() -> None:
    noise = [f"progress {n} ok" for n in range(50_000)]
    part = failing_part(log("F401 unused import `os`", *noise))
    assert "F401 unused import" in part
    assert part.count("\n") < MAX_LINES + 100


def test_a_flood_before_the_symptoms_does_not_push_them_out() -> None:
    noise = [f"progress {n} ok" for n in range(50_000)]
    part = failing_part(log(*noise, "ERROR tests/test_main.py - KeyError"))
    assert "KeyError" in part


def test_lines_that_differ_only_in_numbers_are_collapsed() -> None:
    part = failing_part(log(*(f"downloading {n}%" for n in range(1000)), "boom"))
    assert part.count("downloading") == 1 and "boom" in part


def test_what_was_cut_is_said() -> None:
    distinct = [
        f"line {chr(97 + n % 26)}{chr(97 + n // 26 % 26)}{chr(97 + n // 676)}"
        for n in range(5000)
    ]
    assert "lines skipped" in failing_part(log(*distinct))


def test_a_key_block_inside_the_cut_part_is_still_hidden() -> None:
    block = f"-----BEGIN {KEY}-----\nMIIEowIBAAKCAQEAtestonly\n-----END {KEY}-----"
    noise = [f"progress {n} ok" for n in range(5000)]
    part = failing_part(log(block, *noise, "error: failed"))
    assert "MIIEowIBAAKCAQEAtestonly" not in part


def test_a_value_on_the_line_after_its_name_is_hidden() -> None:
    part = failing_part(log("password:", "  hunter2hunter2", "error: failed"))
    assert "hunter2hunter2" not in part


def test_an_exit_code_line_far_from_the_end_is_kept() -> None:
    noise = [f"progress {n} ok" for n in range(50_000)]
    part = failing_part(log("step exited with exit code 3", *noise))
    assert "exit code 3" in part
