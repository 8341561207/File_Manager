# Member 3 authentication, review, and audit

Authentication uses Argon2 password hashing through `pwdlib` and signed JWT
access tokens. `get_current_user` is the shared async dependency. Users receive
one or more seeded roles through `user_roles`; client users also carry a
`client_id`, and every client-facing file or validation endpoint checks that
scope. No public account-registration endpoint exists.

Create the first Admin interactively after applying migrations:

```powershell
uv run python -m backend.scripts.bootstrap_user --email admin@example.com --username admin --role ADMIN
```

The password is prompted for and never appears in command history. A client
user requires `--client-id`. Development generates an ephemeral signing key if
`JWT_SECRET_KEY` is absent; set a persistent strong secret outside development.

Member 2 validation persistence creates a review row for a successful
validation of a pending submission candidate. Review decisions are stored in
`review_decisions`, separate from validation findings. Approvals move to
`APPROVED_PENDING_ACTIVATION`, then call Member 1's
`activate_approved_file_version` service with the expected current file
snapshot and decision ID. Successful activation moves the review to
`ACTIVATED`; a temporary failure remains retryable; a stale pointer becomes
`STALE_CONFLICT` and cannot be retried with the old snapshot. A fresh
validation of the still-pending candidate creates a new review with the latest
current-file snapshot.

Reviewer endpoints are under `/reviews`; Admin-only audit reads are under
`/reviews/audit`. Audit rows and review decisions are append-only in PostgreSQL.
Audit event details contain identifiers and safe metadata only, never tokens,
passwords, credentials, or file content.
