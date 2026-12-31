# Client-Based File Structure Validation and Approval System

Shared starter repository for the three-member team.

## Stack
- Python 3.13
- FastAPI
- PostgreSQL, SQLAlchemy 2.x and Alembic
- Pydantic v2
- pytest
- React + Vite
- `uv` for Python dependency/environment management; Git/GitHub for version control

## Team ownership
- **Member 1:** `backend/file_management/` — client prefix resolution, uploads, private storage, SHA-256 duplicate detection and Standard File versions.
- **Member 2:** `backend/validation/` — CSV/XLSX extraction, schema inference, deterministic structural validation and gated LLM semantic suggestions.
- **Member 3:** `backend/access_control/`, `backend/review/`, `backend/audit/` — authentication, RBAC, reviewer workflow and audit trail.

Shared areas (`backend/contracts/`, `backend/core/`, `backend/database/`, `backend/api/`, `backend/main.py`) require coordination.

## Python setup with uv
Install uv first, then from the repository root:

```bash
uv python install 3.13
uv venv --python 3.13
uv sync --group dev
```

The project uses `pyproject.toml` as the canonical uv dependency definition. Commit `uv.lock` after running `uv lock`.

Alternative requirements-file installation:

```bash
uv venv
uv pip install --python .venv/Scripts/python.exe -r requirements.txt
```

On macOS/Linux use `.venv/bin/python` instead of `.venv/Scripts/python.exe`.

## Run backend

```bash
uv run alembic upgrade head
uv run uvicorn backend.main:app --reload --loop backend.main:selector_event_loop
```

Health endpoint: `http://127.0.0.1:8000/health`. Interactive API docs are at
`http://127.0.0.1:8000/docs`.

After migrations, create the first Admin interactively:

```powershell
uv run python -m backend.scripts.bootstrap_user --email admin@example.com --username admin --role ADMIN
```

The backend exposes authenticated client, file, standard, validation, review,
and audit APIs. Frontend-to-backend wiring is intentionally left for the next
work session. Production storage must use private B2; local storage is limited
to development and tests.

## Run tests

```bash
uv run pytest
```

## Frontend setup

```bash
cd frontend
npm install
npm run dev
```

## Environment
Copy `.env.example` to `.env` and set local PostgreSQL credentials. Never commit `.env`, cloud credentials, JWT secrets or uploaded file contents.

## Backend handoff
See [docs/backend_completion_review.md](docs/backend_completion_review.md) for
the complete changes, API paths, migration, test results, and remaining review
checks. Member-specific implementation notes are in the three handoff docs.
