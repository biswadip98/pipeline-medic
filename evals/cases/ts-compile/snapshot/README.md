# shoplite

A tiny three-service shop, used as a demo target for an AI DevOps agent.

| Service    | Stack                 | Port | Endpoints                      |
|------------|-----------------------|------|--------------------------------|
| catalog    | Python 3.12, FastAPI  | 8001 | `GET /health`, `GET /products` |
| orders     | Python 3.12, FastAPI  | 8002 | `GET /health`, `POST /orders`  |
| storefront | Node 22, TS, Express  | 3000 | `GET /health`, `GET /`         |

## Run locally

Each command goes in its own terminal.

```sh
cd services/catalog && uv run uvicorn app.main:app --port 8001
cd services/orders && uv run uvicorn app.main:app --port 8002
cd services/storefront && npm ci && npm run build && npm start
```

```sh
curl -X POST localhost:8002/orders -H 'content-type: application/json' -d '{"product_id": 1}'
```

`orders` checks the product id against `catalog` (`CATALOG_URL`, default
`http://localhost:8001`). It returns 404 for an unknown product and 503 if
catalog is unreachable. Between Docker containers, set `CATALOG_URL` explicitly.

## CI

Each service has a workflow in `.github/workflows/` that installs, lints, tests
and builds the Docker image. It runs on pull requests and pushes to `main`, only
when files in that service's folder change.
