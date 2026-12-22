# Shared contracts — initial scaffold

The initial Pydantic v2 contracts are in `backend/contracts/`:
- `FileContext`: Member 1 → Member 2.
- `ValidationResult`: Member 2 → Member 3.
- `ReviewDecision`: Member 3 review output.

The field names in these files are based on the handoff documents. Before implementation, all three members must confirm exact types, enum values, nullability, issue-code representation and contract versioning. Do not create duplicate module-local handoff models.
