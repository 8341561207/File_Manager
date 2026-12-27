# Member 1 file management and versioning

## Storage and upload

Production storage is private Backblaze B2 through `B2Storage`. Local storage is
available only for development and tests. Configure `STORAGE_BACKEND=b2` and
the four B2 settings outside development. Uploads validate CSV/XLSX content,
enforce the configured size limit, hash the original bytes with SHA-256, and
preserve the original filename exactly. Names over 255 characters are rejected.

Every upload filename must start with the registered client prefix followed
by an underscore, for example `ACME_submission.csv` for prefix `ACME`. A new
filename can be uploaded as a Submission. Standard uploads must use the
established Standard filename. Selecting Submission for that filename is
rejected; selecting Standard for a different filename is rejected with the
existing Standard filename in the message. Re-uploading the same exact
filename and same bytes is rejected with HTTP 409. Different bytes under the
established Standard filename create the next `PENDING` Standard logical
version. Any byte-level content change, including added records, qualifies.
Admin activation makes it current. Changed bytes under an existing Submission
filename create a pending Submission version and still require validation and
Reviewer approval. Deleted files do not block reuse of their names.
PostgreSQL advisory locks serialize concurrent hash and filename checks.

## Logical versions

`logical_files` identifies a document by exact `(client_id, file_type,
filename)`. `logical_file_versions` stores each uploaded file, monotonically
increasing version number, and lifecycle state. Uploads create `PENDING`
versions; they never replace the current file. `LogicalFile.current_file_id`
selects the active version. Replaced versions become `SUPERSEDED`; rejected
candidates become `REJECTED`.

`list_files` returns only versions that are both marked `ACTIVE` and selected by
the current pointer. An exact historical file can still be retrieved by its
authorized `file_id` through `get_file` or `/files/{file_id}/download`.

## Activation

`activate_approved_file_version` requires an immutable approved decision,
candidate file ID, expected current file ID, and client ID. It locks the logical
file, verifies the review snapshot, updates the pointer and lifecycle states,
and flushes without committing. Member 3 owns the surrounding transaction and
sets the review to `ACTIVATED` only after this succeeds. A stale snapshot raises
`StaleFileVersionError`; a completed retry is idempotent.

Standard-file activation remains in `standard_versions.py` and synchronizes
`client_current_standard`, `current_standard_files`, and the logical-file
pointer. Historical standard versions remain retrievable by exact version ID.

## Member 2 retrieval

```python
submission = await get_file(db, file_id, client_id)
standard = await get_standard_file(db, standard_version_id, client_id)
try:
    consume(submission.content, standard.content)
finally:
    submission.content.close()
    standard.content.close()
```

`get_validation_context` is an internal handoff and includes the exact standard
version and private storage key. It must not be returned to an untrusted caller.

## API and transaction notes

- `/files` supports upload, current-version metadata listing, exact metadata,
  version history, and exact-file download.
- `/standards/current` returns the exact current standard. Standard activation
  is Admin-only; standard downloads use the exact `standard_version_id`.
- Upload owns its database transaction. PostgreSQL and B2 cannot share an
  atomic transaction; if metadata persistence fails, the service attempts to
  delete the new object and logs cleanup failure by file ID.
- File deletion is not exposed; historical references are preserved.
