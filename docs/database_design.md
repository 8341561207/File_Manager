# Backend database design

Alembic is the single migration history. The current head is
`20261224_0004`, after the initial Member 1 schema, shared identifier alignment,
and Member 2 validation persistence.

The schema contains client and file metadata; immutable standard versions and
their current pointers; JSONB client records; validation runs and findings;
users, roles, and role assignments; logical files and uploaded versions; review
queue entries and immutable review decisions; and append-only audit events.

`logical_files` identifies a document by exact `(client_id, file_type,
filename)`. `logical_file_versions` links every stored file version and tracks
its lifecycle. `logical_files.current_file_id` is the authoritative active
pointer. Existing files are backfilled by exact filename and file type; the
current standard pointer is preserved, while other legacy groups select their
latest upload as the initial current version.

`reviews` references an exact validation run and stores the expected current
file snapshot. `review_decisions` is separate from validation results and is
immutable after insert. `audit_logs` is append-only at the database layer.
Only one open review may exist for a candidate at a time; terminal stale reviews
can be followed by a fresh review after revalidation.
Review approval and file activation use one shared transaction after the
decision is durably recorded; temporary activation failures remain retryable.

Apply migrations with `uv run alembic upgrade head`. Integration tests require
a separate `TEST_DATABASE_URL` database migrated to the same head; tests refuse
to use the application database.
