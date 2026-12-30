import React, { useMemo, useState } from "react";
import ClientSearchFilter from "../components/ClientSearchFilter.jsx";
import { ChevronDownIcon, RefreshCwIcon } from "../components/Icons.jsx";

function HighlightedSummary({ text }) {
  return text.split(/(\*\*[^*]+\*\*)/g).map((part, index) => {
    if (part.startsWith("**") && part.endsWith("**")) {
      return (
        <mark className="schema-summary-highlight" key={index}>
          {part.slice(2, -2)}
        </mark>
      );
    }
    return part;
  });
}

function reviewBadgeTone(status) {
  if (status === "ACTIVATED") return "badge-success";
  if (status === "PENDING_REVIEW" || status === "APPROVED_PENDING_ACTIVATION") {
    return "badge-warning";
  }
  return "badge-error";
}

function issueTone(issueType) {
  if (issueType === "MISSING_COLUMN" || issueType === "SEMANTIC_MATCHER_ERROR") {
    return "var(--danger)";
  }
  if (issueType === "ADDED_COLUMN" || issueType === "SEMANTIC_COLUMN_MATCH") {
    return "var(--success)";
  }
  if (issueType === "DATA_TYPE_MISMATCH") return "var(--warning)";
  return "var(--text-primary)";
}

export default function ReviewPage({
  clients,
  reviews,
  busy,
  onDecide,
  onRetryActivate,
  onRefresh,
}) {
  const [selectedClientId, setSelectedClientId] = useState("");
  const [statusFilter, setStatusFilter] = useState("ALL_OPEN");
  const [openReviewId, setOpenReviewId] = useState(null);
  const [reasons, setReasons] = useState({});

  const clientById = useMemo(
    () => new Map(clients.map((client) => [client.client_id, client])),
    [clients]
  );

  const filteredReviews = useMemo(() => {
    return reviews.filter((review) => {
      if (selectedClientId && review.client_id !== selectedClientId) return false;
      if (statusFilter !== "ALL_OPEN" && review.review_status !== statusFilter) return false;
      return true;
    });
  }, [reviews, selectedClientId, statusFilter]);

  function resolveClientLabel(review) {
    const fallback = clientById.get(review.client_id);
    const name = review.client_name || fallback?.client_name || "Client";
    const prefix = review.client_prefix || fallback?.client_prefix;
    return prefix ? `${name} (${prefix}_)` : name;
  }

  const pendingCount = reviews.filter(
    (item) => item.review_status === "PENDING_REVIEW"
  ).length;

  return (
    <>
      <header className="page-header">
        <div>
          <div className="page-title-row">
            <h1 className="page-title">Review queue</h1>
            <span className={`badge ${pendingCount > 0 ? "badge-warning" : "badge-neutral"}`}>
              <span className="badge-dot" aria-hidden="true" />
              <span className="mono">{pendingCount} pending</span>
            </span>
          </div>
          <p className="page-subtitle">
            Review schema differences before accepting changes. Rejecting deletes the uploaded file from bucket storage.
          </p>
        </div>

        <div className="header-actions">
          <ClientSearchFilter
            id="review-client-filter"
            clients={clients}
            value={selectedClientId}
            onChange={(nextId) => {
              setSelectedClientId(nextId);
              setOpenReviewId(null);
            }}
            placeholder="Search clients..."
          />

          <select
            aria-label="Filter reviews by status"
            className="select"
            value={statusFilter}
            onChange={(event) => setStatusFilter(event.target.value)}
          >
            <option value="ALL_OPEN">All open</option>
            <option value="PENDING_REVIEW">Pending review</option>
            <option value="APPROVED_PENDING_ACTIVATION">Approved (pending activation)</option>
            <option value="ACTIVATION_FAILED">Activation failed</option>
          </select>

          <button
            type="button"
            className="btn btn-secondary"
            disabled={busy}
            onClick={onRefresh}
          >
            <RefreshCwIcon size={14} />
            <span>Refresh</span>
          </button>
        </div>
      </header>

      {filteredReviews.length === 0 ? (
        <div className="empty-state">
          <strong>No reviews match this filter</strong>
          <span>
            {selectedClientId
              ? "Try clearing the client search filter or switching status."
              : "New uploads with schema changes will appear here for review."}
          </span>
        </div>
      ) : (
        <section className="review-list" aria-label="Schema diff inspector">
          {filteredReviews.map((review) => {
            const isOpen = openReviewId === review.review_id;
            const summaryIssue = review.issues.find(
              (issue) => issue.issue_type === "SCHEMA_CHANGE_SUMMARY"
            );
            const detailIssues = review.issues.filter(
              (issue) => issue.issue_type !== "SCHEMA_CHANGE_SUMMARY"
            );
            const changeCount = detailIssues.length;

            return (
              <article
                key={review.review_id}
                className={`review-card ${isOpen ? "open" : ""}`}
              >
                <button
                  type="button"
                  className="review-summary-btn"
                  aria-expanded={isOpen}
                  onClick={() =>
                    setOpenReviewId((prev) =>
                      prev === review.review_id ? null : review.review_id
                    )
                  }
                >
                  <div className="review-summary-left">
                    <span style={{ fontWeight: 500, color: "var(--text-primary)" }}>
                      {resolveClientLabel(review)}
                    </span>
                    <span style={{ color: "var(--text-muted)" }}>/</span>
                    <span className="mono">
                      {review.filename || "Uploaded file"}
                    </span>
                    <span className="badge badge-neutral mono">
                      {changeCount} {changeCount === 1 ? "change" : "changes"}
                    </span>
                  </div>

                  <div className="review-summary-right">
                    <span className="mono" style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                      {new Date(review.created_at).toLocaleString()}
                    </span>
                    <span className={`badge ${reviewBadgeTone(review.review_status)}`}>
                      <span className="badge-dot" aria-hidden="true" />
                      <span>{review.review_status.replaceAll("_", " ")}</span>
                    </span>
                    <span
                      style={{
                        display: "inline-flex",
                        color: "var(--text-secondary)",
                        transform: isOpen ? "rotate(180deg)" : "rotate(0deg)",
                        transition: "transform 120ms ease-out",
                      }}
                    >
                      <ChevronDownIcon size={16} />
                    </span>
                  </div>
                </button>

                {isOpen && (
                  <div className="review-body">
                    {summaryIssue && (
                      <div className="schema-summary-box">
                        <HighlightedSummary text={summaryIssue.explanation} />
                      </div>
                    )}

                    {detailIssues.length > 0 && (
                      <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                        {detailIssues.map((issue) => (
                          <div className="issue-card" key={issue.issue_id}>
                            <div className="issue-card-top">
                              <span
                                className="mono"
                                style={{
                                  fontSize: 12,
                                  fontWeight: 500,
                                  color: issueTone(issue.issue_type),
                                }}
                              >
                                {issue.issue_type}
                              </span>
                              {issue.confidence && (
                                <span
                                  className={`badge ${
                                    issue.confidence === "High"
                                      ? "badge-success"
                                      : issue.confidence === "Medium"
                                        ? "badge-warning"
                                        : "badge-error"
                                  }`}
                                >
                                  <span className="badge-dot" aria-hidden="true" />
                                  <span>{issue.confidence} confidence</span>
                                </span>
                              )}
                            </div>

                            {(issue.expected_column || issue.actual_column) && (
                              <div className="issue-cols-grid">
                                {issue.expected_column && (
                                  <div className="issue-col-pill">
                                    <span style={{ color: "var(--text-muted)" }}>Expected: </span>
                                    <span>
                                      {issue.expected_column}
                                      {issue.expected_data_type ? ` (${issue.expected_data_type})` : ""}
                                    </span>
                                  </div>
                                )}
                                {issue.actual_column && (
                                  <div className="issue-col-pill">
                                    <span style={{ color: "var(--text-muted)" }}>Actual: </span>
                                    <span>
                                      {issue.actual_column}
                                      {issue.actual_data_type ? ` (${issue.actual_data_type})` : ""}
                                    </span>
                                  </div>
                                )}
                              </div>
                            )}

                            <p style={{ margin: 0, fontSize: 12, color: "var(--text-secondary)" }}>
                              {issue.explanation}
                            </p>
                          </div>
                        ))}
                      </div>
                    )}

                    {review.review_status === "PENDING_REVIEW" ? (
                      <div className="review-decision-bar">
                        <input
                          type="text"
                          className="input"
                          aria-label="Optional decision reason"
                          placeholder="Optional decision reason..."
                          value={reasons[review.review_id] || ""}
                          onChange={(event) =>
                            setReasons((prev) => ({
                              ...prev,
                              [review.review_id]: event.target.value,
                            }))
                          }
                        />
                        <div className="row-actions">
                          <button
                            type="button"
                            className="btn btn-destructive"
                            disabled={busy}
                            onClick={() =>
                              onDecide(review, "REJECTED", reasons[review.review_id])
                            }
                          >
                            Reject file
                          </button>
                          <button
                            type="button"
                            className="btn btn-primary"
                            disabled={busy}
                            onClick={() =>
                              onDecide(review, "APPROVED", reasons[review.review_id])
                            }
                          >
                            Accept changes &amp; process
                          </button>
                        </div>
                      </div>
                    ) : (
                      <div className="review-decision-bar" style={{ justifyContent: "flex-end" }}>
                        <button
                          type="button"
                          className="btn btn-primary"
                          disabled={busy}
                          onClick={() => onRetryActivate(review)}
                        >
                          Retry activation
                        </button>
                      </div>
                    )}
                  </div>
                )}
              </article>
            );
          })}
        </section>
      )}
    </>
  );
}
