# Backend completion review

**Feature branch:** `feature/backend-completion`  
**Starting point:** current `main` plus Member 3's pushed auth/RBAC branch  
**Frontend integration:** intentionally left for the next work session

## What changed

### Uploads and file versions

- Uploads reject empty and over-255-character filenames. Valid filenames are
  stored exactly as received; there is no truncation or normalization.
- Duplicate identity is SHA-256 within a client, across filenames and file
  types. A duplicate returns the existing metadata and avoids a second B2
  upload. PostgreSQL advisory transaction locks serialize concurrent requests
  for the same client/hash.
- New uploads create a `PENDING` `logical_file_versions` row. They do not move
  `logical_files.current_file_id`.
- `list_files` returns only `ACTIVE` versions selected by that pointer. Exact
  historical versions remain retrievable by file ID.
- Approval activation checks the immutable approval decision, candidate,
  expected-current snapshot, and client. It locks the logical file, changes the
  prior version to `SUPERSEDED`, marks the candidate `ACTIVE`, and updates the
  pointer. It flushes without committing so the review caller can commit the
  state changes together. Repeating completed activation is safe.
- Standard activation and rollback also synchronize the logical-file pointer.

### Authentication, permissions, and APIs

- Argon2 password hashing, JWT login, `/auth/me`, database-backed roles, and
  client ownership checks are wired into the API.
- `backend.scripts.bootstrap_user` creates an Admin, Reviewer, Viewer, or
  client-scoped user interactively. Passwords are prompted for, not placed in
  command arguments. Development gets an ephemeral signing key when none is
  set; shared environments require a configured key.
- Production configuration requires B2. Local storage remains available for
  development and tests.
- Registered APIs cover clients, file upload/list/metadata/history/download,
  current standard and standard download/activation, validation runs/results,
  review decisions/activation retries, and Admin audit reads.
- File upload responses report duplicates with `is_duplicate=true` and HTTP
  200. New uploads return HTTP 201.

### Review and audit workflow

- A successful validation of a pending submission candidate creates a review
  row in the same transaction as the validation result. Failed validations do
  not enter the queue.
- Review decisions live separately from validation runs and are immutable.
- Approval is first recorded as `APPROVED_PENDING_ACTIVATION`. Activation then
  moves the review to `ACTIVATED`. Temporary failures are retryable; stale
  expected-current values become `STALE_CONFLICT` and cannot be retried against
  a newer current version. A new validation can create a fresh review for a
  still-pending candidate with a new snapshot.
- Audit entries record safe IDs and workflow metadata. PostgreSQL blocks update
  or deletion of audit rows and review decisions.

## Database migration

Added Alembic revision `20261224_0004` after `20261224_0003`. It creates the
user/role tables, logical file/version tables, review tables, and audit table;
seeds the four roles; backfills existing files by exact client/type/filename;
preserves current standard selections; and installs append-only triggers.

The revision chain is linear through `20261224_0004`. Offline upgrade SQL
compilation succeeded. The isolated test branch was migrated through
`20261224_0004` and used for PostgreSQL integration tests. The shared app Neon
database was not intentionally migrated as part of this verification; check it
separately with `uv run alembic current` while `DATABASE_URL` points to that
database.

## Verification

- Full suite against the isolated PostgreSQL test database: **129 passed, 0
  skipped**.
- The test fixture verified that `TEST_DATABASE_URL` is different from the
  application `DATABASE_URL`; it never fell back to the application database.
- Alembic history and offline SQL generation succeeded.
- FastAPI OpenAPI generation succeeded and includes the backend API routes.
- B2 was not contacted; storage behavior was tested with the existing mocks.

## Review notes

1. Configure a separate disposable PostgreSQL `TEST_DATABASE_URL`, migrate it
   through `20261224_0004`, then rerun the PostgreSQL integration tests. This
   exercises the migration, advisory-lock upload behavior, version activation,
   review flow, and append-only triggers against PostgreSQL.
2. Confirm the B2 bucket and production environment variables before deploying.
3. Frontend calls, token storage, CORS policy, and UI wiring remain for the
   next work session.

## Important interface

```python
await activate_approved_file_version(
    db,
    client_id=client_id,
    candidate_file_id=file_id,
    expected_current_file_id=expected_current_file_id,
    approval_decision_id=decision_id,
)
```

The service does not commit. Its caller owns the transaction that also updates
the review state and audit record.
