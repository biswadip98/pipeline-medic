# Python lint or format failure (ruff)

**ID:** RB-003

## Symptoms
- The lint step fails and tests never start.
- `F401 [*] '<name>' imported but unused`
- `I001 [*] Import block is un-sorted or un-formatted`
- `E501 Line too long`
- `Would reformat: <file>` followed by `1 file would be reformatted`

## Likely causes
- Leftover imports or variables after editing.
- Code committed without running the formatter.
- A ruff upgrade that added or tightened a rule.

## Diagnosis
1. Note each rule code, file and line.
2. In the service folder run `uv run ruff check .` and
   `uv run ruff format --check .`.
3. Preview automatic changes: `uv run ruff check --diff .`
4. Check whether an "unused" name is used indirectly (re-export, side effect).

## Safe fix
- `uv run ruff check --fix .` then `uv run ruff format .`
- Fix what remains by hand, changing only the reported lines.
- Run `uv run pytest` afterwards: a removed import can matter.

## Do NOT
- Add `# noqa` or ignore the rule just to pass.
- Change the ruff settings in `pyproject.toml`.
- Use `--unsafe-fixes`.
- Reformat unrelated files.

## Escalate when
- The finding points to a real bug (for example an undefined name) and the
  correct code is not obvious.
- Many untouched files fail at once, which suggests a tool upgrade.
- The only way through is to change lint rules.
