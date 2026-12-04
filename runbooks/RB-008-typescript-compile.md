# TypeScript type check failure

**ID:** RB-008

## Symptoms
- The lint and type-check step, or `npm run build`, fails.
- `error TS2322: Type '<a>' is not assignable to type '<b>'`
- `error TS2339: Property '<name>' does not exist on type '<type>'`
- `error TS2345: Argument of type ... is not assignable`
- `error TS2307: Cannot find module '<name>'`

## Likely causes
- A value may be `string` or `undefined` where another type is required,
  common with `process.env`.
- A type or function signature changed but its callers did not.
- A missing type package, or an import path without the `.js` extension.

## Diagnosis
1. Read the file, line and column. Start with the first error.
2. Compare that line with its previous version.
3. In the service folder run `npm ci && npm run lint`.
4. Work out what the value really is at run time.

## Safe fix
- Convert or validate the value, for example `Number(value)` with a default.
- Update callers to match a deliberate signature change.
- Run `npm run lint && npm test && npm run build`.

## Do NOT
- Use `any`, `as` casts, `!` or `@ts-ignore` to silence the error.
- Turn off `strict` or change `tsconfig.json`.
- Exclude the file from the type check.

## Escalate when
- The correct type depends on intent that the code does not show.
- Many files fail after a TypeScript or library upgrade.
- The fix needs a change to compiler settings or a new dependency.
