# Generator fixtures

Small sample projects for `scripts/render-generator-fixtures.py`. CI renders OpsForge's
generated DevOps files for each one, validates them, then builds and starts the stack with
Docker Compose (`scripts/validate-generated-files.sh`).

- `django-postgres`: a Django app at the repository root on PostgreSQL. `/health` queries the database.
- `fastapi-react`: a FastAPI API in `backend/` using Redis, and a static frontend in `frontend/`.
  `/health` pings Redis. The frontend build writes `VITE_API_URL` into the page, which proves
  the generated build arguments reach the build.

Dependencies use version ranges on purpose: these apps only exist to be built in CI.
