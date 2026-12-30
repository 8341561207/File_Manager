# Member 2 handoff

Owns `backend/validation/`:
- CSV/XLSX extraction and generic schema inference.
- Deterministic structural comparison.
- Similarity candidate filtering for the separate validation API.
- LLM semantic comparison and brief summaries for ingestion schema changes.
- Pydantic validation of all model output.

The ingestion LLM receives only column names, inferred data types, and
positions. It may identify differently named columns as semantically related,
including across data types; deterministic code reports type changes and
derives missing/additional columns only when semantic analysis succeeded. The
LLM never receives records, approves/rejects uploads, renames columns, or
changes standards.

Upload ingestion invokes semantic analysis when structural comparison finds
schema differences. A validated LLM summary is shown in the review queue with
column names highlighted; detailed findings remain stored for audit. If LLM
analysis is unavailable, the upload still enters review, but differently named
columns are not labeled missing/additional until an operator verifies them.
Human approval remains required.

Input: Member 1's shared `FileContext` and authorized file retrieval/current-standard schema service.
Output: shared `ValidationResult` from `backend/contracts/validation_contracts.py`, preserving client/file/standard-version IDs for Member 3.

The HTTP endpoint accepts only `client_id` and `file_id`; it resolves internal
storage metadata server-side. `get_file(db, file_id, client_id)` retrieves the
exact submission, and `get_standard_file(db, standard_version_id, client_id)`
retrieves the exact standard. Persisting a non-failed validation of a pending
submission also creates its review queue row in the same database transaction.
