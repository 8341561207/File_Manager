import React, { useEffect, useMemo, useRef, useState } from "react";
import { apiRequest, downloadProtectedFile } from "../api/client.js";
import FilesSearchFilter, {
  formatUploadDate,
  getFileActions,
} from "../components/FilesSearchFilter.jsx";
import {
  ArrowUpFromLineIcon,
  PlusIcon,
  RefreshCwIcon,
  UploadIcon,
  XIcon,
} from "../components/Icons.jsx";

function statusTone(status) {
  if (status === "PROCESSED" || status === "ACTIVE" || status === "APPROVED") {
    return "badge-success";
  }
  if (status === "PENDING_REVIEW" || status === "UPLOADED" || status === "PENDING") {
    return "badge-warning";
  }
  if (status === "REJECTED" || status === "FAILED" || status === "DELETED") {
    return "badge-error";
  }
  return "badge-neutral";
}

function formatBytes(size) {
  if (typeof size !== "number" || Number.isNaN(size)) return "";
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / (1024 * 1024)).toFixed(2)} MB`;
}

export default function FilesPage({
  token,
  clients,
  clientId,
  onSelectClient,
  selectedClient,
  files,
  isAdmin,
  busy,
  onCreateClient,
  onUploadFile,
  onDeleteFile,
  onRefresh,
  onError,
}) {
  const fileInputRef = useRef(null);
  const [createOpen, setCreateOpen] = useState(false);
  const [clientName, setClientName] = useState("");
  const [clientPrefix, setClientPrefix] = useState("");
  const [uploadFileObj, setUploadFileObj] = useState(null);
  const [dragging, setDragging] = useState(false);
  const [statusFilter, setStatusFilter] = useState("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedFileIds, setSelectedFileIds] = useState([]);
  const [selectedStatuses, setSelectedStatuses] = useState([]);
  const [selectedDates, setSelectedDates] = useState([]);
  const [selectedActions, setSelectedActions] = useState([]);
  const [versionModal, setVersionModal] = useState(null);

  useEffect(() => {
    setSelectedFileIds([]);
    setSelectedStatuses([]);
    setSelectedDates([]);
    setSelectedActions([]);
    setSearchQuery("");
  }, [clientId]);

  function clearAllFilters() {
    setSearchQuery("");
    setSelectedFileIds([]);
    setSelectedStatuses([]);
    setSelectedDates([]);
    setSelectedActions([]);
  }

  const sortedClients = useMemo(
    () =>
      [...clients].sort((a, b) =>
        a.client_name.localeCompare(b.client_name, undefined, { sensitivity: "base" })
      ),
    [clients]
  );

  const filteredFiles = useMemo(() => {
    const query = searchQuery.trim().toLowerCase();

    return files.filter((file) => {
      if (statusFilter === "active") {
        if (file.file_status !== "PROCESSED" && file.file_status !== "APPROVED") {
          return false;
        }
      } else if (statusFilter === "pending") {
        if (file.file_status !== "PENDING_REVIEW" && file.file_status !== "UPLOADED") {
          return false;
        }
      } else if (statusFilter === "rejected") {
        if (file.file_status !== "REJECTED" && file.file_status !== "FAILED") {
          return false;
        }
      } else if (statusFilter === "deleted") {
        if (file.file_status !== "DELETED") {
          return false;
        }
      }

      if (selectedFileIds.length > 0 && !selectedFileIds.includes(file.file_id)) {
        return false;
      }

      if (selectedStatuses.length > 0 && !selectedStatuses.includes(file.file_status)) {
        return false;
      }

      if (selectedDates.length > 0) {
        const uploadDate = formatUploadDate(file.uploaded_at);
        if (!selectedDates.includes(uploadDate)) {
          return false;
        }
      }

      const fileActions = getFileActions(file, isAdmin);
      if (
        selectedActions.length > 0 &&
        !fileActions.some((action) => selectedActions.includes(action))
      ) {
        return false;
      }

      if (query) {
        const uploadedText = file.uploaded_at
          ? new Date(file.uploaded_at).toLocaleString().toLowerCase()
          : "";
        const matches =
          file.filename.toLowerCase().includes(query) ||
          (file.file_format || "").toLowerCase().includes(query) ||
          (file.file_status || "").toLowerCase().includes(query) ||
          uploadedText.includes(query) ||
          fileActions.some((action) => action.toLowerCase().includes(query));
        if (!matches) {
          return false;
        }
      }

      return true;
    });
  }, [
    files,
    statusFilter,
    searchQuery,
    selectedFileIds,
    selectedStatuses,
    selectedDates,
    selectedActions,
    isAdmin,
  ]);

  async function handleCreateSubmit(event) {
    event.preventDefault();
    const ok = await onCreateClient(clientName, clientPrefix);
    if (ok) {
      setClientName("");
      setClientPrefix("");
      setCreateOpen(false);
    }
  }

  async function handleUploadSubmit(event) {
    event.preventDefault();
    if (!uploadFileObj || !clientId) return;
    const ok = await onUploadFile(uploadFileObj);
    if (ok) {
      setUploadFileObj(null);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  }

  async function openVersions(file) {
    try {
      const rows = await apiRequest(
        `/files/${file.file_id}/versions?client_id=${encodeURIComponent(file.client_id)}`,
        { token }
      );
      setVersionModal({ filename: file.filename, versions: rows });
    } catch (err) {
      onError(err);
    }
  }

  const requiredPrefix = selectedClient ? `${selectedClient.client_prefix}_` : "PREFIX_";

  return (
    <>
      <header className="page-header">
        <div>
          <h1 className="page-title">Files &amp; validation</h1>
          <p className="page-subtitle">
            Select a client workspace, upload CSV or XLSX files, and track schema validation.
          </p>
        </div>
        <div className="header-actions">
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

      <section className="surface-card" aria-label="Client workspace">
        <div className="client-toolbar">
          <div className="client-selector-group">
            <label htmlFor="active-client-select" className="field-label">
              Active client
            </label>
            <select
              id="active-client-select"
              className="select"
              value={clientId}
              onChange={(event) => onSelectClient(event.target.value)}
            >
              <option value="">Choose a client</option>
              {sortedClients.map((client) => (
                <option key={client.client_id} value={client.client_id}>
                  {client.client_name} · {client.client_prefix}
                </option>
              ))}
            </select>

            {selectedClient && (
              <div className="prefix-chip" title={`Required filename prefix for ${selectedClient.client_name}`}>
                <span className="field-label">Required prefix</span>
                <span className="mono" style={{ color: "var(--accent-champagne)" }}>
                  {requiredPrefix}
                </span>
              </div>
            )}
          </div>

          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => setCreateOpen((prev) => !prev)}
          >
            <PlusIcon size={14} />
            <span>{createOpen ? "Close" : "Create client"}</span>
          </button>
        </div>

        {createOpen && (
          <form onSubmit={handleCreateSubmit} className="create-client-grid">
            <label className="field">
              <span className="field-label">Client name</span>
              <input
                type="text"
                className="input"
                placeholder="Acme Corp"
                maxLength={150}
                value={clientName}
                onChange={(event) => setClientName(event.target.value)}
                required
              />
            </label>
            <label className="field">
              <span className="field-label">Unique prefix</span>
              <input
                type="text"
                className="input mono"
                placeholder="ACME"
                maxLength={30}
                value={clientPrefix}
                onChange={(event) => setClientPrefix(event.target.value.toUpperCase())}
                required
              />
            </label>
            <div className="row-actions" style={{ justifyContent: "flex-start" }}>
              <button type="submit" className="btn btn-primary" disabled={busy}>
                Save client
              </button>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => setCreateOpen(false)}
              >
                Cancel
              </button>
            </div>
          </form>
        )}
      </section>

      <section className="surface-card" aria-label="Upload partner data">
        <div className="section-bar">
          <h2 className="section-title">Upload partner data</h2>
          <span className="mono" style={{ fontSize: 12, color: "var(--text-secondary)" }}>
            {requiredPrefix}*.csv | xlsx
          </span>
        </div>

        <form onSubmit={handleUploadSubmit}>
          <div
            className={`dropzone ${dragging ? "dragging" : ""}`}
            onDragOver={(event) => {
              event.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={(event) => {
              event.preventDefault();
              setDragging(false);
              const dropped = event.dataTransfer.files?.[0];
              if (dropped) setUploadFileObj(dropped);
            }}
          >
            <input
              ref={fileInputRef}
              type="file"
              accept=".csv,.xlsx"
              className="sr-only"
              onChange={(event) => setUploadFileObj(event.target.files?.[0] || null)}
            />

            <div className="dropzone-info">
              <div className="dropzone-icon">
                <UploadIcon size={16} />
              </div>
              <div className="dropzone-text">
                <p className="dropzone-primary">
                  {uploadFileObj
                    ? `${uploadFileObj.name} (${formatBytes(uploadFileObj.size)})`
                    : "Drop .csv or .xlsx here, or browse"}
                </p>
                <p className="dropzone-secondary">
                  Filename must start with <span className="mono">{requiredPrefix}</span>. Matching structures ingest automatically; schema changes route to review.
                </p>
              </div>
            </div>

            <div className="row-actions">
              <button
                type="button"
                className="btn btn-secondary"
                disabled={busy}
                onClick={() => fileInputRef.current?.click()}
              >
                Browse
              </button>
              <button
                type="submit"
                className="btn btn-primary"
                disabled={busy || !clientId || !uploadFileObj}
              >
                <ArrowUpFromLineIcon size={15} />
                <span>{busy ? "Uploading..." : "Upload file"}</span>
              </button>
            </div>
          </div>
        </form>
      </section>

      <section style={{ display: "flex", flexDirection: "column", gap: 10 }} aria-label="Client files">
        <div className="section-bar">
          <h2 className="section-title">
            Client files{" "}
            <span className="mono" style={{ fontSize: 12, color: "var(--text-muted)", marginLeft: 6 }}>
              {filteredFiles.length}
            </span>
          </h2>
          <div className="files-toolbar-right">
            <FilesSearchFilter
              files={files}
              isAdmin={isAdmin}
              searchQuery={searchQuery}
              onSearchChange={setSearchQuery}
              selectedFileIds={selectedFileIds}
              onChangeFileIds={setSelectedFileIds}
              selectedStatuses={selectedStatuses}
              onChangeStatuses={setSelectedStatuses}
              selectedDates={selectedDates}
              onChangeDates={setSelectedDates}
              selectedActions={selectedActions}
              onChangeActions={setSelectedActions}
              onClearAll={clearAllFilters}
            />
            {/* status tabs removed; filtering handled by search/filter */}
          </div>
        </div>

        {!clientId ? (
          <div className="empty-state">
            <strong>Select a client</strong>
            <span>Choose or create a client above to view its files.</span>
          </div>
        ) : filteredFiles.length === 0 ? (
          <div className="empty-state">
            <strong>No files in this view</strong>
            <span>Upload a CSV or XLSX file, or adjust your search and filters.</span>
            {(searchQuery ||
              selectedFileIds.length > 0 ||
              selectedStatuses.length > 0 ||
              selectedDates.length > 0 ||
              selectedActions.length > 0) && (
              <div style={{ marginTop: 12 }}>
                <button type="button" className="btn btn-secondary btn-sm" onClick={clearAllFilters}>
                  Clear search &amp; filters
                </button>
              </div>
            )}
          </div>
        ) : (
          <div className="table-card">
            <table className="data-table">
              <thead>
                <tr>
                  <th scope="col">File</th>
                  <th scope="col">Status</th>
                  <th scope="col">Uploaded</th>
                  <th scope="col" style={{ textAlign: "right" }}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {filteredFiles.map((file) => {
                  const objectRemoved = ["DELETED", "REJECTED", "FAILED"].includes(
                    file.file_status
                  );
                  return (
                    <tr key={file.file_id}>
                      <td>
                        <div className="file-cell">
                          <span className="mono">{file.filename}</span>
                          <span className="format-tag">{file.file_format}</span>
                        </div>
                      </td>
                      <td>
                        <span className={`badge ${statusTone(file.file_status)}`}>
                          <span className="badge-dot" aria-hidden="true" />
                          <span>{file.file_status}</span>
                        </span>
                      </td>
                      <td className="mono" style={{ color: "var(--text-secondary)" }}>
                        {new Date(file.uploaded_at).toLocaleString()}
                      </td>
                      <td style={{ textAlign: "right" }}>
                        <div className="row-actions">
                          {!objectRemoved && (
                            <button
                              type="button"
                              className="btn btn-secondary btn-sm"
                              disabled={busy}
                              onClick={() =>
                                downloadProtectedFile(
                                  `/files/${file.file_id}/download?client_id=${encodeURIComponent(clientId)}`,
                                  file.filename,
                                  token
                                ).catch(onError)
                              }
                            >
                              Download
                            </button>
                          )}
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            disabled={busy}
                            onClick={() => openVersions(file)}
                          >
                            Versions
                          </button>
                          {isAdmin &&
                            (file.file_status === "DELETED" ? (
                              <span
                                className="badge badge-neutral"
                                style={{ fontSize: 11 }}
                              >
                                Permanently deleted
                              </span>
                            ) : file.file_status === "REJECTED" ? (
                              <span
                                className="badge badge-error"
                                style={{ fontSize: 11 }}
                              >
                                Rejected &amp; deleted
                              </span>
                            ) : file.file_status === "FAILED" ? (
                              <span
                                className="badge badge-error"
                                style={{ fontSize: 11 }}
                              >
                                Failed &amp; deleted
                              </span>
                            ) : (
                              <button
                                type="button"
                                className="btn btn-destructive btn-sm"
                                disabled={busy}
                                onClick={() => onDeleteFile(file)}
                              >
                                Delete
                              </button>
                            ))}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {versionModal && (
        <div
          className="modal-backdrop"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) setVersionModal(null);
          }}
        >
          <section className="modal-card" role="dialog" aria-modal="true" aria-labelledby="versions-modal-title">
            <div className="modal-header">
              <div>
                <h2 id="versions-modal-title" className="mono">
                  {versionModal.filename}
                </h2>
                <p style={{ margin: "4px 0 0", fontSize: 12, color: "var(--text-secondary)" }}>
                  Logical version history for this document
                </p>
              </div>
              <button
                type="button"
                className="btn-ghost"
                aria-label="Close"
                onClick={() => setVersionModal(null)}
              >
                <XIcon size={16} />
              </button>
            </div>
            <div className="modal-body">
              {versionModal.versions.length === 0 ? (
                <p style={{ margin: 0, color: "var(--text-secondary)" }}>No version records found.</p>
              ) : (
                <div className="table-card">
                  <table className="data-table" style={{ minWidth: 0 }}>
                    <thead>
                      <tr>
                        <th>Version</th>
                        <th>Status</th>
                        <th>Current</th>
                      </tr>
                    </thead>
                    <tbody>
                      {versionModal.versions.map((ver) => (
                        <tr key={ver.file_id}>
                          <td className="mono">v{ver.version_no}</td>
                          <td>
                            <span className={`badge ${statusTone(ver.status)}`}>
                              <span className="badge-dot" aria-hidden="true" />
                              <span>{ver.status}</span>
                            </span>
                          </td>
                          <td>
                            {ver.is_current ? (
                              <span className="badge badge-champagne">Current active</span>
                            ) : (
                              <span style={{ color: "var(--text-muted)" }}>—</span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </section>
        </div>
      )}
    </>
  );
}
