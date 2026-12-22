# Development workflow

1. Keep `main` (or the repository's agreed integration branch) stable.
2. Each member creates a feature branch for their owned module.
3. Do not commit secrets, `.env`, uploaded files, `.venv`, `node_modules` or generated artifacts.
4. Shared contract, database, core, API and application-entry changes require team coordination.
5. Run `uv run pytest` before opening a PR.
6. Open a PR into the agreed integration branch and describe changed files, tests, assumptions and integration dependencies.
7. Integrate in phases: contracts → independent modules → upload/validation → review → end-to-end hardening.
