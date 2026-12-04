# Python module not found

**ID:** RB-001

## Symptoms
- Test collection stops before any test runs.
- `ModuleNotFoundError: No module named '<module>'`
- `ImportError while importing test module '<path>'`
- The container exits at start with the same error.

## Likely causes
- New code imports a third-party package that is not in `pyproject.toml`.
- A runtime package was added to the `dev` group, so the image does not have it.
- A local module was moved or misspelled.

## Diagnosis
1. Note the module name and the file that imports it.
2. Decide whether it is ours (under `app/`) or third party.
3. For third party, find the package that provides it. The import name and the
   package name often differ (`yaml` comes from `pyyaml`).
4. Check `dependencies` in the service's `pyproject.toml`.
5. Read the change that added the import: is the new package really needed?

## Safe fix
- Third party, needed at runtime: in the service folder run `uv add <package>`.
- Needed only by tests: `uv add --dev <package>`.
- Our own module: correct the import path.
- Commit `pyproject.toml` and `uv.lock` together, then run `uv sync --locked`
  and `uv run pytest`.

## Do NOT
- Add a `pip install` line to the Dockerfile or CI.
- Wrap the import in `try/except` to hide the error.
- Edit `uv.lock` by hand.
- Guess a package name. A look-alike package can be malicious.

## Escalate when
- You cannot say for certain which package provides the module.
- The package is private, unmaintained or new to the company.
- The fix needs a change outside the service folder.
