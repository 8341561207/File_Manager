import React, { useEffect, useMemo, useState } from "react";
import { apiRequest } from "../api/client.js";
import ClientSearchFilter from "../components/ClientSearchFilter.jsx";
import { ChevronLeftIcon, RefreshCwIcon } from "../components/Icons.jsx";
import {
  applyColumnTransformation,
  DEFAULT_TRANSFORMATION_OPTIONS,
} from "../utils/transformations.js";
import {
  getReviewIssueExplanation,
  getReviewIssueTitle,
} from "../utils/reviewIssueText.js";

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
  token,
  clients,
  reviews,
  busy,
  onDecide,
  onRetryActivate,
  onRefresh,
}) {
  const [selectedClientId, setSelectedClientId] = useState("");
  const [statusFilter, setStatusFilter] = useState("ALL_OPEN");
  const [activeReviewId, setActiveReviewId] = useState(null);
  const [reasons, setReasons] = useState({});

  const [preview, setPreview] = useState(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState("");
  const [columnTransforms, setColumnTransforms] = useState({});
  const [previewReloadKey, setPreviewReloadKey] = useState(0);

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

  const activeReview = useMemo(
    () => reviews.find((review) => review.review_id === activeReviewId) || null,
    [reviews, activeReviewId]
  );

  useEffect(() => {
    if (!activeReviewId) {
      setPreview(null);
      setPreviewError("");
      setColumnTransforms({});
      return;
    }
    let cancelled = false;
    setPreview(null);
    setColumnTransforms({});
    setPreviewLoading(true);
    setPreviewError("");
    apiRequest(`/reviews/${activeReviewId}/preview`, { token })
      .then((data) => {
        if (cancelled) return;
        setPreview(data);
        setColumnTransforms(data.stored_transformations || {});
      })
      .catch((err) => {
        if (cancelled) return;
        setPreview(null);
        setPreviewError(err?.message || "Could not load file preview.");
      })
      .finally(() => {
        if (!cancelled) setPreviewLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [activeReviewId, token, previewReloadKey]);

  function resolveClientLabel(review) {
    const fallback = clientById.get(review.client_id);
    const name = review.client_name || fallback?.client_name || "Client";
    const prefix = review.client_prefix || fallback?.client_prefix;
    return prefix ? `${name} (${prefix}_)` : name;
  }

  const pendingCount = reviews.filter(
    (item) => item.review_status === "PENDING_REVIEW"
  ).length;

  const transformationOptions =
    preview?.available_transformations?.length > 0
      ? preview.available_transformations
      : DEFAULT_TRANSFORMATION_OPTIONS;

  const transformedRecords = useMemo(() => {
    if (!preview?.records?.length) return [];
    return preview.records.map((row) => {
      const next = {};
      for (const col of preview.columns) {
        const transformId = columnTransforms[col] || "none";
        next[col] = applyColumnTransformation(row[col], transformId);
      }
      return next;
    });
  }, [preview, columnTransforms]);

  if (activeReview) {
    const summaryIssue = activeReview.issues.find(
      (issue) => issue.issue_type === "SCHEMA_CHANGE_SUMMARY"
    );
    const detailIssues = activeReview.issues.filter(
      (issue) => issue.issue_type !== "SCHEMA_CHANGE_SUMMARY"
    );
    const semanticSuggestions = detailIssues.filter(
      (issue) => issue.issue_type === "SEMANTIC_MATCH_SUGGESTION"
    );
    const otherDetailIssues = detailIssues.filter(
      (issue) => issue.issue_type !== "SEMANTIC_MATCH_SUGGESTION"
    );
    const activeTransformCount = Object.values(columnTransforms).filter(
      (id) => id && id !== "none"
    ).length;

    return (
      <>
        <header className="page-header">
          <div>
            <div className="review-back-row">
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setActiveReviewId(null)}
              >
                <ChevronLeftIcon size={14} />
                <span>Back to review queue</span>
              </button>
              <span className={`badge ${reviewBadgeTone(activeReview.review_status)}`}>
                <span className="badge-dot" aria-hidden="true" />
                <span>{activeReview.review_status.replaceAll("_", " ")}</span>
              </span>
            </div>
            <h1 className="page-title" style={{ marginTop: 10 }}>
              {activeReview.filename || "Uploaded file"}
            </h1>
            <p className="page-subtitle">
              {resolveClientLabel(activeReview)} · Uploaded{" "}
              {new Date(activeReview.created_at).toLocaleString()} · {detailIssues.length}{" "}
              {detailIssues.length === 1 ? "schema change" : "schema changes"}
            </p>
          </div>
        </header>

        {summaryIssue && (
          <section className="surface-card" aria-label="Schema summary">
            <h2 className="section-title">Schema summary</h2>
            <div className="schema-summary-box">
              <HighlightedSummary text={summaryIssue.explanation} />
            </div>
          </section>
        )}

        <section className="surface-card" aria-label="First 5 records preview and transformations">
          <div className="section-bar">
            <div>
              <h2 className="section-title">
                First 5 records &amp; column transformations
                {activeTransformCount > 0 && (
                  <span className="badge badge-champagne" style={{ marginLeft: 10 }}>
                    {activeTransformCount} active
                  </span>
                )}
              </h2>
              <p className="page-subtitle" style={{ marginTop: 4 }}>
                Select a transformation from any column dropdown to apply it across every row in that column and store it with the client schema.
              </p>
            </div>
            {preview && (
              <span className="mono" style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                Showing {transformedRecords.length} of {preview.total_rows} rows
              </span>
            )}
          </div>

          {previewLoading ? (
            <div className="empty-state">
              <strong>Loading file preview…</strong>
              <span>Extracting the first five records from storage.</span>
            </div>
          ) : previewError ? (
            <div className="alert alert-error" role="alert">
              <span>{previewError}</span>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setPreviewReloadKey((current) => current + 1)}
              >
                Retry preview
              </button>
            </div>
          ) : !preview || preview.columns.length === 0 ? (
            <div className="empty-state">
              <strong>No preview records available</strong>
              <span>The uploaded file has no extractable columns or rows.</span>
            </div>
          ) : (
            <div className="table-card">
              <table className="data-table review-preview-table">
                <thead>
                  <tr>
                    <th scope="col" className="mono" style={{ width: 44 }}>
                      #
                    </th>
                    {preview.columns.map((col) => {
                      const selectedTransform = columnTransforms[col] || "none";
                      const isTransformed = selectedTransform !== "none";
                      return (
                        <th scope="col" key={col}>
                          <div className="col-transform-header">
                            <span className="mono col-transform-name" title={col}>
                              {col}
                            </span>
                            <select
                              aria-label={`Transformation for ${col}`}
                              className={`select col-transform-select ${
                                isTransformed ? "active" : ""
                              }`}
                              disabled={activeReview.review_status !== "PENDING_REVIEW"}
                              value={selectedTransform}
                              onChange={(event) => {
                                const nextId = event.target.value;
                                setColumnTransforms((prev) => {
                                  const updated = { ...prev };
                                  if (nextId === "none") {
                                    delete updated[col];
                                  } else {
                                    updated[col] = nextId;
                                  }
                                  return updated;
                                });
                              }}
                            >
                              {transformationOptions.map((opt) => (
                                <option key={opt.id} value={opt.id} title={opt.description}>
                                  {opt.label}
                                </option>
                              ))}
                            </select>
                          </div>
                        </th>
                      );
                    })}
                  </tr>
                </thead>
                <tbody>
                  {transformedRecords.map((row, rowIndex) => (
                    <tr key={rowIndex}>
                      <td className="mono" style={{ color: "var(--text-muted)" }}>
                        {rowIndex + 1}
                      </td>
                      {preview.columns.map((col) => {
                        const val = row[col];
                        const isTransformed =
                          columnTransforms[col] && columnTransforms[col] !== "none";
                        return (
                          <td
                            key={col}
                            className={`mono ${isTransformed ? "cell-transformed" : ""}`}
                          >
                            {val === null || val === undefined || val === "" ? (
                              <span style={{ color: "var(--text-muted)" }}>—</span>
                            ) : (
                              String(val)
                            )}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        {detailIssues.length > 0 && (
          <section className="surface-card" aria-label="Schema changes">
            <h2 className="section-title">Detected schema changes</h2>
            {semanticSuggestions.length > 0 && (
              <div style={{ marginTop: 12 }}>
                <h3 className="section-title">Possible column matches</h3>
                <div className="table-card">
                  <table className="data-table review-semantic-table">
                    <thead>
                      <tr>
                        <th scope="col">Expected column</th>
                        <th scope="col">Uploaded column</th>
                        <th scope="col">What this may mean</th>
                        <th scope="col">Match likelihood</th>
                      </tr>
                    </thead>
                    <tbody>
                      {semanticSuggestions.map((issue) => (
                        <tr key={issue.issue_id}>
                          <td className="mono">
                            {issue.expected_column || "—"}
                            {issue.expected_data_type
                              ? ` (${issue.expected_data_type})`
                              : ""}
                          </td>
                          <td className="mono">
                            {issue.actual_column || "—"}
                            {issue.actual_data_type ? ` (${issue.actual_data_type})` : ""}
                          </td>
                          <td>{getReviewIssueExplanation(issue)}</td>
                          <td>
                            {issue.confidence ? (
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
                                <span>{issue.confidence}</span>
                              </span>
                            ) : (
                              "Not available"
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
            {otherDetailIssues.length > 0 && (
              <div
                style={{
                  display: "flex",
                  flexDirection: "column",
                  gap: 8,
                  marginTop: 12,
                }}
              >
                {otherDetailIssues.map((issue) => (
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
                        {getReviewIssueTitle(issue)}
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
                              {issue.expected_data_type
                                ? ` (${issue.expected_data_type})`
                                : ""}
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
                      {getReviewIssueExplanation(issue)}
                    </p>
                  </div>
                ))}
              </div>
            )}
          </section>
        )}

        <section className="surface-card" aria-label="Review decision">
          {activeReview.review_status === "PENDING_REVIEW" ? (
            <div className="review-decision-bar" style={{ borderTop: 0, paddingTop: 0 }}>
              <input
                type="text"
                className="input"
                aria-label="Optional decision reason"
                placeholder="Optional decision reason..."
                value={reasons[activeReview.review_id] || ""}
                onChange={(event) =>
                  setReasons((prev) => ({
                    ...prev,
                    [activeReview.review_id]: event.target.value,
                  }))
                }
              />
              <div className="row-actions">
                <button
                  type="button"
                  className="btn btn-destructive"
                  disabled={busy}
                  onClick={async () => {
                    const ok = await onDecide(
                      activeReview,
                      "REJECTED",
                      reasons[activeReview.review_id]
                    );
                    if (ok) setActiveReviewId(null);
                  }}
                >
                  Reject file
                </button>
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={busy || previewLoading || !preview || Boolean(previewError)}
                  onClick={async () => {
                    const ok = await onDecide(
                      activeReview,
                      "APPROVED",
                      reasons[activeReview.review_id],
                      columnTransforms
                    );
                    if (ok) setActiveReviewId(null);
                  }}
                >
                  Accept changes &amp; process
                </button>
              </div>
            </div>
          ) : (
            <div
              className="review-decision-bar"
              style={{ borderTop: 0, paddingTop: 0, justifyContent: "flex-end" }}
            >
              <button
                type="button"
                className="btn btn-primary"
                disabled={busy}
                onClick={() => onRetryActivate(activeReview)}
              >
                Retry activation
              </button>
            </div>
          )}
        </section>
      </>
    );
  }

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
            Open any review to inspect the first 5 records, configure column transformations, and approve or reject schema changes.
          </p>
        </div>

        <div className="header-actions">
          <ClientSearchFilter
            id="review-client-filter"
            clients={clients}
            value={selectedClientId}
            onChange={(nextId) => {
              setSelectedClientId(nextId);
              setActiveReviewId(null);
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
            const detailIssues = review.issues.filter(
              (issue) => issue.issue_type !== "SCHEMA_CHANGE_SUMMARY"
            );
            const changeCount = detailIssues.length;

            return (
              <article key={review.review_id} className="review-card">
                <button
                  type="button"
                  className="review-summary-btn"
                  onClick={() => setActiveReviewId(review.review_id)}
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
                    <span className="btn btn-secondary btn-sm">Open review</span>
                  </div>
                </button>
              </article>
            );
          })}
        </section>
      )}
    </>
  );
}
