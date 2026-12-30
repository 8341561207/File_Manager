# Shared backend contracts

Pydantic v2 contracts live in `backend/contracts/`; modules use those shared
types instead of defining duplicate request or response models.

- `FileContext` carries the exact uploaded file and exact standard version from
  Member 1 to validation. `storage_key` remains backend-only.
- `ValidationResult` carries the validation run, client, file, standard version,
  status, and findings from Member 2.
- `ReviewDecisionRequest` identifies the review, validation run, client, file,
  standard version, and expected current file snapshot. `ReviewDecisionResponse`
  returns the durable decision ID and review state.
- File-version state is separate from review state. Versions use `PENDING`,
  `ACTIVE`, `SUPERSEDED`, or `REJECTED`; reviews use `PENDING_REVIEW`,
  `APPROVED_PENDING_ACTIVATION`, `ACTIVATED`, `REJECTED`,
  `ACTIVATION_FAILED`, or `STALE_CONFLICT`.

## Activation boundary

Member 3 records an immutable approval first, then calls
`backend.file_management.versioning.activate_approved_file_version` with
`client_id`, `candidate_file_id`, `expected_current_file_id`, and
`approval_decision_id`. The service verifies the approved decision and review,
locks the logical file, checks the review snapshot, updates the current pointer
and lifecycle states, then flushes without committing. The caller commits the
activation and review status together. Retrying a completed activation is safe;
a changed current version raises `StaleFileVersionError`.
