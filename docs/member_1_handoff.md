# Member 1 handoff

Owns `backend/file_management/`:
- `upload.py`: orchestrate upload flow.
- `storage.py`: local/R2 private object storage adapter.
- `duplicate.py`: SHA-256 duplicate detection (initial proposal: per-client).
- `client_service.py`: resolve client from filename prefix and enforce authenticated-client match.
- `standard_versions.py`: immutable version history, current pointer, physical current-standard synchronization and explicit rollback.

Output to Member 2: shared `FileContext` from `backend/contracts/file_contracts.py`, preserving IDs and metadata. Never send file bytes in JSON; provide an authorized backend file retrieval interface.

Do not implement Member 2 validation or Member 3 RBAC/review logic.
