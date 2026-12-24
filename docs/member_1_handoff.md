# Member 1 file management and storage

## Architecture

`backend/file_management/storage.py` defines `ObjectStorage`, `B2Storage`,
`LocalStorage`, and `get_storage()`. Upload orchestration and format checks live
in `upload.py`; DB models use the shared `Base` and asynchronous session; standard activation
and rollback are in `standard_versions.py`; `retrieval.py` is the backend handoff
for Member 2. No validation engine, review workflow, authentication, or RBAC is
implemented here.

## Configuration

Set `STORAGE_BACKEND=local` for development or `STORAGE_BACKEND=b2` for the
private Backblaze bucket. B2 requires `B2_KEY_ID`, `B2_APPLICATION_KEY`,
`B2_BUCKET_NAME`, and `B2_ENDPOINT_URL`. Credentials are read from `.env` and
are not included here. `LOCAL_STORAGE_PATH` defaults to `./.storage` and
`MAX_UPLOAD_SIZE_MB` defaults to 25. `.env` is ignored by Git.

## Database

Alembic revisions create `clients`, `files`, `standard_file_versions`,
`client_current_standard`, `current_standard_files`, and `client_records`.
The primary-key columns are `clients.client_id`, `files.file_id`,
`standard_file_versions.standard_version_id`, and `client_records.record_id`,
matching the shared contracts and cross-member foreign keys. The follow-up
migration renames the initial columns without dropping data. `current_standard_files`
is a physical PostgreSQL table. `activate_approved_standard`
and `rollback_standard` lock the client row and update both current-standard
tables in one transaction. Versions are immutable and unique by client/version.
Extracted records use one JSONB table with a GIN index. `persist_records` only
inserts supplied rows and does not choose the business persistence policy.

## Upload and retrieval

`await upload_file(db, client_id=..., filename=..., content=..., file_type=...)`
hashes the binary, checks the 25 MB default limit and CSV/XLSX content, generates
an opaque UUID-based key, stores the object, and commits metadata. If the DB
commit fails, it attempts object cleanup and logs a cleanup failure by file ID.
The app does not claim atomicity across PostgreSQL and B2. SHA-256 lookup scope
is passed as `duplicate_scope` (`global`, `client`, or `client_and_type`); the
default is `client_and_type`, and duplicate rejection is opt-in.

Member 2 can call:

```python
from backend.file_management.retrieval import get_file, get_standard_file

submission = await get_file(db, file_id, client_id)
standard = await get_standard_file(db, standard_version_id, client_id)
try:
    member_2_extract(submission.content, standard.content)
finally:
    submission.content.close()
    standard.content.close()
```

`await get_validation_context(db, file_id=..., client_id=...,
standard_version_id=...)` requires the exact standard version supplied by the
caller. The context includes an internal storage key for backend handoff; it is
not a public API response.

## Member 3 integration boundary

Member 3 may `await activate_approved_standard` only after approval is recorded,
and may `await rollback_standard` only after authorization. Authentication and
authorization are not included in this module. The current scaffold exposes no
agreed current-user dependency, so privileged routes are intentionally not
registered yet. File deletion is also deferred until the team decides historical
reference and archival behavior.

## Business decisions still needed

1. Whether standard-file extracted rows enter `client_records`.
2. Whether submission rows append, replace, or wait for approval.
3. Business-record uniqueness key.
4. Duplicate scope and whether matches are rejected. The service makes scope
   selectable and reports a match; rejection is opt-in.
5. Filename-prefix delimiter and case rules. Current resolver is exact and
   case-sensitive, defaulting to the text before the first underscore; callers
   can configure a different separator.
6. Deletion/archive policy for files referenced by standards or validations.
7. Exact stage at which submission records are persisted.

## Commands

```cmd
uv run alembic current
uv run alembic upgrade head
uv run pytest
```

The B2 adapter is unit-tested with a mocked client. PostgreSQL migration and
metadata alignment were verified against the configured database. Normal tests
do not require B2 credentials.
