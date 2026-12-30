import React, { useMemo, useState } from "react";
import ClientSearchFilter from "../components/ClientSearchFilter.jsx";
import { RefreshCwIcon } from "../components/Icons.jsx";

function actionTone(action) {
  if (action.includes("rejected") || action.includes("deleted") || action.includes("failed")) {
    return "badge-error";
  }
  if (action.includes("review") || action.includes("stale") || action.includes("deactivated")) {
    return "badge-warning";
  }
  return "badge-success";
}

function summarizeDetails(details) {
  if (!details || typeof details !== "object") return "—";
  const parts = [];
  if (details.filename) parts.push(details.filename);
  if (typeof details.record_count === "number") parts.push(`${details.record_count} rows`);
  if (typeof details.schema_version === "number") parts.push(`schema v${details.schema_version}`);
  if (typeof details.issue_count === "number") parts.push(`${details.issue_count} change(s)`);
  if (details.reason) parts.push(`reason: ${details.reason}`);
  if (details.storage_object_deleted === true) parts.push("bucket object deleted");
  if (details.role) parts.push(`role: ${details.role}`);
  return parts.length > 0 ? parts.join(" · ") : "Recorded";
}

export default function AuditPage({ clients, events, busy, onRefresh }) {
  const [selectedClientId, setSelectedClientId] = useState("");

  const filteredEvents = useMemo(() => {
    if (!selectedClientId) return events;
    return events.filter((event) => event.client_id === selectedClientId);
  }, [events, selectedClientId]);

  return (
    <>
      <header className="page-header">
        <div>
          <h1 className="page-title">Audit trail</h1>
          <p className="page-subtitle">
            Append-only compliance log of uploads, schema approvals, rejections, and account changes.
          </p>
        </div>

        <div className="header-actions">
          <ClientSearchFilter
            id="audit-client-filter"
            clients={clients}
            value={selectedClientId}
            onChange={setSelectedClientId}
            placeholder="Search clients..."
          />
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

      {filteredEvents.length === 0 ? (
        <div className="empty-state">
          <strong>No audit events found</strong>
          <span>Events will appear here as actions occur in the workspace.</span>
        </div>
      ) : (
        <div className="table-card">
          <table className="data-table">
            <thead>
              <tr>
                <th>Timestamp</th>
                <th>Action</th>
                <th>Client</th>
                <th>Entity</th>
                <th>Actor</th>
                <th>Details</th>
              </tr>
            </thead>
            <tbody>
              {filteredEvents.map((event) => (
                <tr key={event.audit_id}>
                  <td className="mono" style={{ color: "var(--text-secondary)", whiteSpace: "nowrap" }}>
                    {new Date(event.created_at).toLocaleString()}
                  </td>
                  <td>
                    <span className={`badge ${actionTone(event.action)} mono`} style={{ fontSize: 11 }}>
                      <span className="badge-dot" aria-hidden="true" />
                      <span>{event.action}</span>
                    </span>
                  </td>
                  <td>
                    {event.client_name ? (
                      <span>
                        {event.client_name}{" "}
                        {event.client_prefix && (
                          <span className="mono" style={{ color: "var(--text-muted)" }}>
                            ({event.client_prefix}_)
                          </span>
                        )}
                      </span>
                    ) : (
                      <span style={{ color: "var(--text-muted)" }}>Workspace</span>
                    )}
                  </td>
                  <td className="mono">
                    {event.details?.filename || event.entity_type}
                  </td>
                  <td style={{ color: "var(--text-secondary)" }}>
                    {event.actor_username || event.actor_email || "System"}
                  </td>
                  <td style={{ color: "var(--text-secondary)" }}>
                    {summarizeDetails(event.details)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
