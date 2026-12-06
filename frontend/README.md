# PipelineMedic dashboard

A read-only Next.js dashboard for incidents (decision D33).

```
make api   # the API, http://127.0.0.1:8000
make ui    # this dashboard, http://127.0.0.1:3000
```

Sign in by pasting an API token (`uv run medic-admin create-user ...`).

## How the token is kept safe

- The browser talks only to this Next.js server, never to the API.
- The server checks the token, then keeps it in an `httpOnly`, `SameSite=Strict`
  cookie. Page scripts cannot read such a cookie.
- Server components read the cookie and call the API. The files that touch the
  token (`src/lib/session.ts`, `api.ts`, `config.ts`) import `server-only`, so a
  build fails if a client component imports them.
- `src/test/no-token-in-browser.test.tsx` checks all of this.

## Settings (server side only, see `.env.example`)

- `MEDIC_API_URL`: where the API is. Default `http://127.0.0.1:8000`.
- `COOKIE_SECURE=true`: set it when serving over HTTPS.

## Commands

`npm run dev`, `npm test`, `npm run lint`, `npm run typecheck`, `npm run build`.
Next.js here is a newer version than most guides describe: the docs that match
it are in `node_modules/next/dist/docs/` (see `AGENTS.md`).
