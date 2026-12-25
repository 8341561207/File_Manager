# Member 3 handoff

Owns `backend/access_control/`, `backend/review/` and `backend/audit/`.
Implement authentication, backend-enforced Admin/Reviewer/Viewer permissions,
review queue and approve/reject decisions, and append-only audit events.

Consume Member 2's shared `ValidationResult` directly. Persist decisions separately
from validation results and preserve `review_id`, `validation_run_id`, `client_id`,
`file_id` and `standard_version_id`. Client users are a separate external actor;
their representation and exact permission policy need team confirmation.

## Client authorization boundary

For a Client user's file operation, first enforce the action permission, then
use `resolve_client_scope(current_user, requested_client_id)` from
`backend.access_control.client_scope`. The helper derives the client ID from
the authenticated user's `client_id`; a request-supplied ID is only checked
for equality and is never the source of ownership. Missing ownership and
mismatches return 403. The helper does not grant an action permission.

Do not infer ownership from a filename prefix. Apply the resolved client ID in
the backend query/service call. Client-scoped handlers must not pass an
unvalidated frontend client ID to file-management services.

## Future file-content routes

- Admin metadata handlers must not return file bytes, storage keys, or call a
  content-retrieval path.
- Reviewer content access must require the existing
  `files:read_pending_content` permission and follow the team-approved
  pending-review eligibility rule. The relationship between ValidationRun
  status and file review eligibility is still awaiting team confirmation.
- Viewer and Client handlers must not expose raw file contents under the
  current permission policy.
- Keep action authorization and client/status filtering in backend code; UI
  visibility is not an authorization boundary.

## Audit service boundary

The proposed audit writer accepts the database session, optional authenticated
user ID, role name, action, entity type and ID, and safe structured details.
It is an interface/design only: persistence is not implemented until the
AuditLog model and transaction policy are approved. Never record passwords,
JWTs, database credentials, secret URLs, or raw file contents. Audit history
must survive account and client deletion; deletion behavior must not cascade
through audit records.

## Implemented Member 3 review

- Persistent `ReviewDecision` history is in
  `backend/database/models/review_decisions.py`.
- Persistent append-only `AuditLog` events are in
  `backend/database/models/audit_logs.py`.
- Review queue, decision history, effective decision, rejection,
  reconsideration, and approval activation integration are in
  `backend/review/review_service.py`.
- Protected endpoints are mounted at `/review`:
  - `GET /review/pending` requires `files:read_pending`
  - `GET /review/runs/{validation_run_id}` requires `files:read_pending`
  - `POST /review/runs/{validation_run_id}/approve` requires `files:approve`
  - `POST /review/runs/{validation_run_id}/reject` requires `files:reject`
  - `POST /review/runs/{validation_run_id}/reconsider` requires reviewer approval/rejection permissions
  - `GET /review/runs/{validation_run_id}/history` requires `files:read_pending`
  - `GET /review/runs/{validation_run_id}/effective` requires `files:read_pending`
  - `GET /review/runs/{validation_run_id}/content` requires `files:read_pending_content`
- Review decisions derive client, file, and standard IDs from `ValidationRun`.
  Request contracts do not accept caller-supplied client/file/standard IDs.
- Reconsideration is allowed only for the latest rejected run when the associated
  file remains `REJECTED` and no newer run exists for that file. Reconsideration
  appends a new decision and never overwrites rejection history.
- Approval invokes Member 1's `activate_approved_standard` with captured
  expected-current-file and expected-current-version IDs. Activation is
  caller-owned and stale conflicts are returned explicitly.
- Audit events are append-only, sanitize sensitive fields, and preserve audit
  history through actor/client deletion using `SET NULL` foreign-key behavior.

## Migration

The new Alembic revision is `20261224_0004`, with parent `20261224_0003`.
It creates `review_decisions` and `audit_logs`; it also provisions auth tables
on fresh databases when they do not already exist. It does not alter earlier
migration revisions and must not be applied against a shared or Neon database.

## Tests

Run focused tests with explicit isolated values:

```cmd
$env:DATABASE_URL='postgresql+psycopg://test:test@localhost/test_app'
$env:TEST_DATABASE_URL='postgresql+psycopg://test:test@localhost/test_isolated'
$env:JWT_SECRET_KEY='test-only-signing-key'
uv run pytest tests/access_control tests/review tests/test_health.py -q
```

PostgreSQL integration tests require a dedicated disposable `TEST_DATABASE_URL`
and must not be the same host, port, and database as `DATABASE_URL`.
