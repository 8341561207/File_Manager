# Member 2 handoff

Owns `backend/validation/`:
- CSV/XLSX extraction and generic schema inference.
- Deterministic structural comparison.
- Similarity candidate filtering and optional LLM semantic suggestions.
- Pydantic validation of all model output.

Use deterministic Python logic for facts. The LLM may only suggest semantic equivalence for eligible candidate pairs with matching normalized data types; it must never approve/reject, rename columns or change standards. If LLM calls fail, retain deterministic results.

Input: Member 1's shared `FileContext` and authorized file retrieval/current-standard schema service.
Output: shared `ValidationResult` from `backend/contracts/validation_contracts.py`, preserving client/file/standard-version IDs for Member 3.

The HTTP endpoint accepts only `client_id` and `file_id`; it resolves internal
storage metadata server-side. `get_file(db, file_id, client_id)` retrieves the
exact submission, and `get_standard_file(db, standard_version_id, client_id)`
retrieves the exact standard. Persisting a non-failed validation of a pending
submission also creates its review queue row in the same database transaction.
