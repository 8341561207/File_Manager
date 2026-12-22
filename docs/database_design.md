# Database design — initial proposal

The uploaded project context proposes these 12 tables:
`clients`, `users`, `roles`, `user_roles`, `files`, `standard_file_versions`,
`client_current_standard`, `current_standard_files`, `validation_runs`,
`validation_issues`, `review_decisions`, `audit_logs`.

The three Standard File tables are physical tables. `current_standard_files`
is synchronized transactionally from `standard_file_versions` joined to
`client_current_standard`. Preserve historical standard versions and the exact
`standard_version_id` used by each validation run.

This document is a starting point, not an approved migration specification.
Coordinate constraints, FK ownership, indexes and lifecycle rules before creating
the first Alembic migration.
