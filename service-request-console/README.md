# Service Request Console

A local application for browsing a service desk's request queue. Filter requests by team, owner and status. All records are synthetic; the app needs no accounts, credentials, or external services at runtime.

## Run locally

Prerequisites: Python 3.12, Node.js 20.19+ (20.x) or 22.12+, npm, and Make.

```sh
make setup
make run
```

Open [Requests](http://127.0.0.1:8765/requests). Stop the server with Ctrl+C. Setup installs dependencies and builds the UI. On subsequent starts, only `make run` is needed. To use a different Python executable, use `make setup PYTHON=/path/to/python3.12`.

If your configured npm mirror is unavailable and you are permitted to use public npm, `npm_config_registry=https://registry.npmjs.org make setup` uses it for that command only.

## Develop and verify

- `frontend/`: React UI. Run `make build` at the project root after editing it, or run `npm run dev` inside `frontend/` for live UI development with the API running on port 8765.
- `backend/`: FastAPI and SQLite. Each server starts with its own copy of the same seed data. Restart the server after backend changes.
- `make test`: run the API tests. [API schema](http://127.0.0.1:8765/openapi.json); [health check](http://127.0.0.1:8765/api/health).

The local Git tag `v1.2.0` identifies the original build. For side-by-side comparison, run the tagged source and a working copy from **separate checkouts**. Run `make setup` in each, then `make run PORT=8765` in one and `make run PORT=8766` in the other. Each frontend calls the API on its own origin.
