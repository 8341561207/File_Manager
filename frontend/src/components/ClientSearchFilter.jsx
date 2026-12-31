import React, { useEffect, useMemo, useRef, useState } from "react";
import { ChevronDownIcon, SearchIcon, XIcon } from "./Icons.jsx";

export default function ClientSearchFilter({
  clients,
  value,
  onChange,
  id = "client-search-filter",
  placeholder = "Filter by client...",
}) {
  const containerRef = useRef(null);
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");

  const sortedClients = useMemo(() => {
    return [...clients].sort((a, b) =>
      a.client_name.localeCompare(b.client_name, undefined, { sensitivity: "base" }) ||
      a.client_prefix.localeCompare(b.client_prefix, undefined, { sensitivity: "base" })
    );
  }, [clients]);

  const selectedClient = useMemo(
    () => sortedClients.find((client) => client.client_id === value) || null,
    [sortedClients, value]
  );

  useEffect(() => {
    if (!open) {
      setQuery(selectedClient ? `${selectedClient.client_name} (${selectedClient.client_prefix}_)` : "");
    }
  }, [open, selectedClient]);

  useEffect(() => {
    function handleOutsideClick(event) {
      if (containerRef.current && !containerRef.current.contains(event.target)) {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", handleOutsideClick);
    return () => document.removeEventListener("mousedown", handleOutsideClick);
  }, []);

  const filteredClients = useMemo(() => {
    const term = query.trim().toLowerCase();
    if (!term) return sortedClients;
    return sortedClients.filter(
      (client) =>
        client.client_name.toLowerCase().includes(term) ||
        client.client_prefix.toLowerCase().includes(term)
    );
  }, [sortedClients, query]);

  function openMenuAndClearSearch() {
    setOpen(true);
    if (selectedClient && query === `${selectedClient.client_name} (${selectedClient.client_prefix}_)`) {
      setQuery("");
    }
  }

  function selectClient(nextId) {
    onChange(nextId);
    const chosen = sortedClients.find((client) => client.client_id === nextId);
    setQuery(chosen ? `${chosen.client_name} (${chosen.client_prefix}_)` : "");
    setOpen(false);
  }

  return (
    <div className="client-combobox" ref={containerRef}>
      <div className="combobox-input-wrap">
        <span className="combobox-icon">
          <SearchIcon size={14} />
        </span>
        <input
          id={id}
          type="text"
          role="combobox"
          aria-autocomplete="list"
          aria-expanded={open}
          aria-controls={`${id}-listbox`}
          aria-label="Search and filter by client"
          className="combobox-input"
          placeholder={placeholder}
          value={query}
          onFocus={openMenuAndClearSearch}
          onClick={openMenuAndClearSearch}
          onChange={(event) => {
            const next = event.target.value;
            setQuery(next);
            setOpen(true);
            if (!next.trim() && value) {
              onChange("");
            }
          }}
          onKeyDown={(event) => {
            if (event.key === "Escape") {
              setOpen(false);
            }
          }}
        />
        <span className="combobox-controls">
          {(value || query) && (
            <button
              type="button"
              className="combobox-clear"
              aria-label="Clear client filter"
              onClick={() => {
                setQuery("");
                onChange("");
                setOpen(true);
              }}
            >
              <XIcon size={13} />
            </button>
          )}
          <button
            type="button"
            className="combobox-toggle"
            aria-label="Toggle client list"
            onClick={() => {
              if (open) {
                setOpen(false);
              } else {
                openMenuAndClearSearch();
              }
            }}
          >
            <ChevronDownIcon size={14} />
          </button>
        </span>
      </div>

      {open && (
        <div id={`${id}-listbox`} role="listbox" className="combobox-menu">
          <button
            type="button"
            role="option"
            aria-selected={!value}
            className={`combobox-option ${!value ? "selected" : ""}`}
            onClick={() => selectClient("")}
          >
            <span>All clients</span>
            <span className="mono" style={{ fontSize: 11, color: "var(--text-muted)" }}>
              {sortedClients.length}
            </span>
          </button>
          {filteredClients.length === 0 ? (
            <div className="combobox-empty">No matching clients</div>
          ) : (
            filteredClients.map((client) => (
              <button
                key={client.client_id}
                type="button"
                role="option"
                aria-selected={value === client.client_id}
                className={`combobox-option ${value === client.client_id ? "selected" : ""}`}
                onClick={() => selectClient(client.client_id)}
              >
                <span>{client.client_name}</span>
                <span className="mono" style={{ fontSize: 11, color: "var(--text-muted)" }}>
                  {client.client_prefix}_
                </span>
              </button>
            ))
          )}
        </div>
      )}
    </div>
  );
}
