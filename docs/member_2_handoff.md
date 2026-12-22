# Member 2 handoff

Owns `backend/validation/`:
- CSV/XLSX extraction and generic schema inference.
- Deterministic structural comparison.
- Similarity candidate filtering and optional LLM semantic suggestions.
- Pydantic validation of all model output.

Use deterministic Python logic for facts. The LLM may only suggest semantic equivalence for eligible candidate pairs with matching normalized data types; it must never approve/reject, rename columns or change standards. If LLM calls fail, retain deterministic results.

Input: Member 1's shared `FileContext` and authorized file retrieval/current-standard schema service.
Output: shared `ValidationResult` from `backend/contracts/validation_contracts.py`, preserving client/file/standard-version IDs for Member 3.
