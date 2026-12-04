# Python dependencies cannot be resolved

**ID:** RB-004

## Symptoms
- Dependency installation fails before lint or tests.
- `No solution found when resolving dependencies`
- `Because <package>==<x> depends on <other><range> ... requirements are unsatisfiable`
- `The lockfile at 'uv.lock' needs to be updated, but '--locked' was provided`

## Likely causes
- Two exact pins that are not compatible with each other.
- A new package that needs a different version of an existing one.
- `pyproject.toml` was edited without updating `uv.lock`.

## Diagnosis
1. Read the resolver's explanation from the top: it names the conflicting pair.
2. Compare `pyproject.toml` with the previous version to see what changed.
3. In the service folder run `uv lock` to reproduce.
4. Check why each pin was added (PR, commit message).

## Safe fix
- Relax or revert the pin that was just introduced, preferring a range
  (`>=`) over an exact version.
- If only the lockfile is stale, run `uv lock`.
- Commit `pyproject.toml` and `uv.lock` together, then run
  `uv sync --locked` and `uv run pytest`.

## Do NOT
- Delete `uv.lock` and regenerate everything: it upgrades unrelated packages.
- Remove `--locked` from CI or the Dockerfile.
- Force an override to silence the conflict.
- Edit `uv.lock` by hand.

## Escalate when
- A pin exists for a security fix or a known bug.
- Resolving it needs a major version upgrade.
- No combination satisfies both requirements.
- Errors mention network, authentication or an unreachable package index.
