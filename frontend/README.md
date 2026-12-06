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
- `DEV_TOKEN_LOGIN=true`: shows "Use a token (dev only)" on the login page. Off by default (D39).
- `GITHUB_OAUTH_CLIENT_ID` / `GITHUB_OAUTH_CLIENT_SECRET` / `GITHUB_OAUTH_REDIRECT_URI`:
  the OAuth App for "Sign In With GitHub" (D38). `next.config.ts` copies only these
  names (and the two above) from the root `.env`; nothing else reaches the dashboard.

## Sign in with GitHub

`/api/auth/github/login` sends the browser to GitHub with `state` and PKCE; the
callback checks `state`, trades the code, and hands GitHub's token to the API, which
asks GitHub who it is. The cookie then holds an 8 hour session token. An admin links
a GitHub account first: `uv run medic-admin link-github --name <user> --github <login>`.
"Use a token (dev only)" on the login page still takes a `medic-admin` token.

## Commands

`npm run dev`, `npm test`, `npm run lint`, `npm run typecheck`, `npm run build`.
Next.js here is a newer version than most guides describe: the docs that match
it are in `node_modules/next/dist/docs/` (see `AGENTS.md`).
