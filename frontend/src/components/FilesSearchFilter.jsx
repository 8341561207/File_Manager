import React, { useEffect, useMemo, useRef, useState } from "react";
import { FilterIcon, SearchIcon, XIcon } from "./Icons.jsx";

export function formatUploadDate(uploadedAt) {
  if (!uploadedAt) return "";
  return new Date(uploadedAt).toLocaleDateString();
}

export function getFileActions(file, isAdmin) {
  const objectRemoved = ["DELETED", "REJECTED", "FAILED"].includes(file.file_status);
  const actions = [];
  if (!objectRemoved) actions.push("Download");
  actions.push("Versions");
  if (isAdmin) {
    if (file.file_status === "DELETED") {
      actions.push("Permanently deleted");
    } else if (file.file_status === "REJECTED") {
      actions.push("Rejected & deleted");
    } else if (file.file_status === "FAILED") {
      actions.push("Failed & deleted");
    } else {
      actions.push("Delete");
    }
  }
  return actions;
}

function toggleItem(list, value) {
  return list.includes(value)
    ? list.filter((item) => item !== value)
    : [...list, value];
}

export default function FilesSearchFilter({
  files,
  isAdmin,
  searchQuery,
  onSearchChange,
  selectedFileIds,
  onChangeFileIds,
  selectedStatuses,
  onChangeStatuses,
  selectedDates,
  onChangeDates,
  selectedActions,
  onChangeActions,
  onClearAll,
}) {
  const containerRef = useRef(null);
  const [filterOpen, setFilterOpen] = useState(false);

  useEffect(() => {
    function handleOutsideClick(event) {
      if (containerRef.current && !containerRef.current.contains(event.target)) {
        setFilterOpen(false);
      }
    }
    function handleEscape(event) {
      if (event.key === "Escape") {
        setFilterOpen(false);
      }
    }
    document.addEventListener("mousedown", handleOutsideClick);
    document.addEventListener("keydown", handleEscape);
    return () => {
      document.removeEventListener("mousedown", handleOutsideClick);
      document.removeEventListener("keydown", handleEscape);
    };
  }, []);

  const fileOptions = useMemo(() => {
    return [...files].sort((a, b) =>
      a.filename.localeCompare(b.filename, undefined, { sensitivity: "base" })
    );
  }, [files]);

  const statusOptions = useMemo(() => {
    const counts = new Map();
    for (const file of files) {
      counts.set(file.file_status, (counts.get(file.file_status) || 0) + 1);
    }
    return Array.from(counts.entries())
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([value, count]) => ({ value, count }));
  }, [files]);

  const dateOptions = useMemo(() => {
    const counts = new Map();
    const latestTs = new Map();
    for (const file of files) {
      const label = formatUploadDate(file.uploaded_at);
      if (!label) continue;
      counts.set(label, (counts.get(label) || 0) + 1);
      const ts = new Date(file.uploaded_at).getTime();
      if (!latestTs.has(label) || ts > latestTs.get(label)) {
        latestTs.set(label, ts);
      }
    }
    return Array.from(counts.entries())
      .sort(([a], [b]) => (latestTs.get(b) || 0) - (latestTs.get(a) || 0))
      .map(([value, count]) => ({ value, count }));
  }, [files]);

  const actionOptions = useMemo(() => {
    const counts = new Map();
    for (const file of files) {
      for (const action of getFileActions(file, isAdmin)) {
        counts.set(action, (counts.get(action) || 0) + 1);
      }
    }
    return Array.from(counts.entries())
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([value, count]) => ({ value, count }));
  }, [files, isAdmin]);

  const activeFilterCount =
    selectedFileIds.length +
    selectedStatuses.length +
    selectedDates.length +
    selectedActions.length;

  return (
    <div className="files-search-filter" ref={containerRef}>
      <div className="files-search-wrap">
        <span className="files-search-icon" aria-hidden="true">
          <SearchIcon size={14} />
        </span>
        <input
          type="text"
          className="files-search-input"
          aria-label="Search files by name, status, upload date, or action"
          placeholder="Search file, status, uploaded, actions..."
          value={searchQuery}
          onChange={(event) => onSearchChange(event.target.value)}
        />
        {searchQuery && (
          <button
            type="button"
            className="files-search-clear"
            aria-label="Clear search"
            onClick={() => onSearchChange("")}
          >
            <XIcon size={13} />
          </button>
        )}
      </div>

      <div className="files-filter-wrap">
        <button
          type="button"
          className={`btn btn-secondary btn-sm files-filter-btn ${
            filterOpen || activeFilterCount > 0 ? "active" : ""
          }`}
          aria-expanded={filterOpen}
          aria-haspopup="dialog"
          onClick={() => setFilterOpen((prev) => !prev)}
        >
          <FilterIcon size={14} />
          <span>Filter</span>
          {activeFilterCount > 0 && (
            <span className="filter-count-pill">{activeFilterCount}</span>
          )}
        </button>

        {filterOpen && (
          <div
            className="files-filter-popover"
            role="dialog"
            aria-label="Filter client files"
          >
            <div className="files-filter-popover-header">
              <span className="files-filter-popover-title">Filter files</span>
              {(activeFilterCount > 0 || searchQuery) && (
                <button
                  type="button"
                  className="btn-ghost files-filter-clear-btn"
                  onClick={onClearAll}
                >
                  Clear all
                </button>
              )}
            </div>

            <div className="files-filter-section">
              <span className="field-label">File (multi-select)</span>
              <div className="files-filter-checklist">
                {fileOptions.length === 0 ? (
                  <span className="files-filter-empty">No files</span>
                ) : (
                  fileOptions.map((file) => (
                    <label key={file.file_id} className="files-filter-check-item">
                      <input
                        type="checkbox"
                        checked={selectedFileIds.includes(file.file_id)}
                        onChange={() =>
                          onChangeFileIds(toggleItem(selectedFileIds, file.file_id))
                        }
                      />
                      <span className="mono files-filter-filename" title={file.filename}>
                        {file.filename}
                      </span>
                      <span className="files-filter-item-count">{file.file_format}</span>
                    </label>
                  ))
                )}
              </div>
            </div>

            <div className="files-filter-section">
              <span className="field-label">Status (multi-select)</span>
              <div className="files-filter-checklist">
                {statusOptions.length === 0 ? (
                  <span className="files-filter-empty">No statuses</span>
                ) : (
                  statusOptions.map((opt) => (
                    <label key={opt.value} className="files-filter-check-item">
                      <input
                        type="checkbox"
                        checked={selectedStatuses.includes(opt.value)}
                        onChange={() =>
                          onChangeStatuses(toggleItem(selectedStatuses, opt.value))
                        }
                      />
                      <span className="mono">{opt.value}</span>
                      <span className="files-filter-item-count">{opt.count}</span>
                    </label>
                  ))
                )}
              </div>
            </div>

            <div className="files-filter-section">
              <span className="field-label">Uploaded (multi-select)</span>
              <div className="files-filter-checklist">
                {dateOptions.length === 0 ? (
                  <span className="files-filter-empty">No upload dates</span>
                ) : (
                  dateOptions.map((opt) => (
                    <label key={opt.value} className="files-filter-check-item">
                      <input
                        type="checkbox"
                        checked={selectedDates.includes(opt.value)}
                        onChange={() =>
                          onChangeDates(toggleItem(selectedDates, opt.value))
                        }
                      />
                      <span className="mono">{opt.value}</span>
                      <span className="files-filter-item-count">{opt.count}</span>
                    </label>
                  ))
                )}
              </div>
            </div>

            <div className="files-filter-section">
              <span className="field-label">Actions (multi-select)</span>
              <div className="files-filter-checklist">
                {actionOptions.length === 0 ? (
                  <span className="files-filter-empty">No actions</span>
                ) : (
                  actionOptions.map((opt) => (
                    <label key={opt.value} className="files-filter-check-item">
                      <input
                        type="checkbox"
                        checked={selectedActions.includes(opt.value)}
                        onChange={() =>
                          onChangeActions(toggleItem(selectedActions, opt.value))
                        }
                      />
                      <span>{opt.value}</span>
                      <span className="files-filter-item-count">{opt.count}</span>
                    </label>
                  ))
                )}
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
