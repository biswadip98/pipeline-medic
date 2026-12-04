# npm lockfile out of sync

**ID:** RB-007

## Symptoms
- `npm ci` fails during dependency installation (CI or image build).
- `npm error code EUSAGE`
- `can only install packages when your package.json and package-lock.json ... are in sync`
- `Missing: <package>@<version> from lock file`
- `Invalid: lock file's <package>@<x> does not satisfy <package>@<y>`

## Likely causes
- `package.json` was edited by hand without running npm.
- Only one of the two files was committed.
- A merge conflict in the lockfile was resolved badly.

## Diagnosis
1. List the packages named in the `Missing` or `Invalid` lines.
2. Compare `package.json` with its previous version.
3. Check whether `package-lock.json` changed in the same commit.
4. Confirm the new dependency is intended and its name is spelled correctly.

## Safe fix
- With the Node version in `.nvmrc`, in the service folder run
  `npm install --package-lock-only`.
- If the dependency was added by mistake, remove it from `package.json`.
- Review the lockfile diff, then run `npm ci && npm run lint && npm test`.
- Commit `package.json` and `package-lock.json` together.

## Do NOT
- Replace `npm ci` with `npm install` in CI or the Dockerfile.
- Delete the lockfile and regenerate it from nothing.
- Use `--force` or `--legacy-peer-deps`.
- Edit the lockfile by hand.

## Escalate when
- The package is unfamiliar or looks like a misspelling of a popular one.
- The lockfile diff changes far more than the named packages.
- Errors mention peer conflicts, authentication or the registry.
