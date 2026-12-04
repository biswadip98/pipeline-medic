# Missing environment variable

**ID:** RB-006

## Symptoms
- The application or test collection fails while importing.
- `KeyError: '<NAME>'` raised from `os.environ[...]`
- `environ[...]` or `os.py` in the traceback
- A settings error such as `<NAME> is required`

## Likely causes
- New code requires a variable that CI and deployments do not set.
- A variable was renamed in code but not in configuration.
- Configuration is read at import time, so every test fails at once.

## Diagnosis
1. Note the variable name and the line that reads it.
2. Search the repository for that name: README, Dockerfile, tests, code.
3. Decide what it is: harmless setting, address, or secret.
4. Check how similar settings in the service provide a default.

## Safe fix
- Harmless setting with an obvious default: read it with
  `os.getenv("<NAME>", "<default>")` and document it in the README.
- Renamed variable: use the existing name.
- Run `uv run pytest` with the variable unset.

## Do NOT
- Invent a value for a password, key, token or production address.
- Commit a secret or a `.env` file.
- Print environment variables to the log while debugging.
- Edit CI workflow files to inject the value.

## Escalate when
- The value is a secret, or points at a real system.
- No safe default exists, or the right value is a business decision.
- The fix requires changing CI or deployment configuration.
