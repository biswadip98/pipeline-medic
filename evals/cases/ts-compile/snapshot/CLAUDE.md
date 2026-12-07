# shoplite

Demo target platform for an AI DevOps agent. Keep it small and simple.

## Layout
- `services/catalog` (Python 3.12, FastAPI, port 8001)
- `services/orders` (Python 3.12, FastAPI, port 8002; calls catalog via `CATALOG_URL`)
- `services/storefront` (Node 22, TypeScript, Express, port 3000)
- `.github/workflows/<service>.yml`: one per service, filtered to that service's folder

## Checks (run inside the service folder)
- Python: `uv sync --locked && uv run ruff check . && uv run ruff format --check . && uv run pytest`
- Node: `npm ci && npm run lint && npm test`
- All: `docker build .`

## Rules
- Services are independent: no shared code, each has its own lockfile and Dockerfile.
- Commit lockfiles.
- Data is in memory only.
