# Member 3 handoff

Owns `backend/access_control/`, `backend/review/` and `backend/audit/`.
Implement authentication, backend-enforced Admin/Reviewer/Viewer permissions,
review queue and approve/reject decisions, and append-only audit events.

Consume Member 2's shared `ValidationResult` directly. Persist decisions separately
from validation results and preserve `review_id`, `validation_run_id`, `client_id`,
`file_id` and `standard_version_id`. Client users are a separate external actor;
their representation and exact permission policy need team confirmation.
