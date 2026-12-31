import React, { useState } from "react";
import { PlusIcon, RefreshCwIcon, XIcon } from "../components/Icons.jsx";

export default function UsersPage({
  currentUser,
  users,
  busy,
  onCreateUser,
  onChangeRole,
  onActivateUser,
  onDeactivateUser,
  onPermanentDeleteUser,
  onRefresh,
}) {
  const [modalOpen, setModalOpen] = useState(false);
  const [username, setUsername] = useState("");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState("VIEWER");
  const [password, setPassword] = useState("");

  async function handleSubmit(event) {
    event.preventDefault();
    const ok = await onCreateUser({ username, email, role, password });
    if (ok) {
      setUsername("");
      setEmail("");
      setRole("VIEWER");
      setPassword("");
      setModalOpen(false);
    }
  }

  return (
    <>
      <header className="page-header">
        <div>
          <h1 className="page-title">User management</h1>
          <p className="page-subtitle">
            Manage account status and roles, and provision workspace users.
          </p>
        </div>

        <div className="header-actions">
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => setModalOpen(true)}
          >
            <PlusIcon size={15} />
            <span>Add user</span>
          </button>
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

      <div className="section-bar">
        <span style={{ fontSize: 12, color: "var(--text-secondary)" }}>
          Administrator access is limited to this page and its API endpoints.
        </span>
        <span className="mono" style={{ fontSize: 12, color: "var(--text-secondary)" }}>
          {users.length} {users.length === 1 ? "account" : "accounts"}
        </span>
      </div>

      {users.length === 0 ? (
        <div className="empty-state">
          <strong>No users found</strong>
        </div>
      ) : (
        <div className="table-card">
          <table className="data-table">
            <thead>
              <tr>
                <th>User</th>
                <th>Email</th>
                <th>Role</th>
                <th>Status</th>
                <th>Created</th>
                <th style={{ textAlign: "right" }}>Actions</th>
              </tr>
            </thead>
            <tbody>
              {users.map((account) => {
                const selectedRole = account.roles?.includes("ADMIN")
                  ? "ADMIN"
                  : account.roles?.includes("REVIEWER")
                    ? "REVIEWER"
                    : "VIEWER";
                const isSelf = account.id === currentUser?.id;

                return (
                  <tr key={account.id}>
                    <td>
                      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                        <span className="avatar-badge">
                          {account.username?.[0]?.toUpperCase() || "U"}
                        </span>
                        <span style={{ fontWeight: 500 }}>{account.username}</span>
                      </div>
                    </td>
                    <td style={{ color: "var(--text-secondary)" }}>{account.email}</td>
                    <td>
                      <select
                        aria-label={`Role for ${account.username}`}
                        className="select select-compact"
                        value={selectedRole}
                        disabled={busy || isSelf}
                        onChange={(event) => onChangeRole(account, event.target.value)}
                      >
                        <option value="VIEWER">Viewer</option>
                        <option value="REVIEWER">Reviewer</option>
                        <option value="ADMIN">Admin</option>
                      </select>
                    </td>
                    <td>
                      {account.is_active ? (
                        <span className="badge badge-success">
                          <span className="badge-dot" aria-hidden="true" />
                          <span>Active</span>
                        </span>
                      ) : (
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          disabled={busy || isSelf}
                          onClick={() => onActivateUser(account)}
                        >
                          Inactive · Activate
                        </button>
                      )}
                    </td>
                    <td className="mono" style={{ color: "var(--text-secondary)" }}>
                      {new Date(account.created_at).toLocaleString()}
                    </td>
                    <td style={{ textAlign: "right" }}>
                      {isSelf ? (
                        <span className="badge badge-neutral">Current account</span>
                      ) : (
                        <div className="row-actions">
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            disabled={busy || !account.is_active}
                            onClick={() => onDeactivateUser(account)}
                          >
                            Deactivate
                          </button>
                          <button
                            type="button"
                            className="btn btn-destructive btn-sm"
                            disabled={busy}
                            onClick={() => onPermanentDeleteUser(account)}
                          >
                            Delete
                          </button>
                        </div>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {modalOpen && (
        <div
          className="modal-backdrop"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget && !busy) setModalOpen(false);
          }}
        >
          <section
            className="modal-card"
            role="dialog"
            aria-modal="true"
            aria-labelledby="add-user-title"
          >
            <div className="modal-header">
              <div>
                <h2 id="add-user-title">Add user</h2>
                <p style={{ margin: "4px 0 0", fontSize: 12, color: "var(--text-secondary)" }}>
                  Passwords are stored as secure Argon2 hashes and never displayed.
                </p>
              </div>
              <button
                type="button"
                className="btn-ghost"
                aria-label="Close"
                disabled={busy}
                onClick={() => setModalOpen(false)}
              >
                <XIcon size={16} />
              </button>
            </div>

            <form onSubmit={handleSubmit} className="modal-body">
              <div className="modal-grid">
                <label className="field">
                  <span className="field-label">Username</span>
                  <input
                    className="input"
                    maxLength={100}
                    placeholder="jdoe"
                    value={username}
                    onChange={(event) => setUsername(event.target.value)}
                    required
                  />
                </label>

                <label className="field">
                  <span className="field-label">Email</span>
                  <input
                    type="email"
                    className="input"
                    maxLength={255}
                    placeholder="jdoe@company.com"
                    value={email}
                    onChange={(event) => setEmail(event.target.value)}
                    required
                  />
                </label>

                <label className="field">
                  <span className="field-label">Role</span>
                  <select
                    className="select"
                    value={role}
                    onChange={(event) => setRole(event.target.value)}
                  >
                    <option value="VIEWER">Viewer</option>
                    <option value="REVIEWER">Reviewer</option>
                    <option value="ADMIN">Admin</option>
                  </select>
                </label>

                <label className="field">
                  <span className="field-label">Temporary password</span>
                  <input
                    type="password"
                    className="input"
                    autoComplete="new-password"
                    minLength={12}
                    maxLength={128}
                    placeholder="Min. 12 characters"
                    value={password}
                    onChange={(event) => setPassword(event.target.value)}
                    required
                  />
                </label>
              </div>

              <div className="modal-footer">
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={busy}
                  onClick={() => setModalOpen(false)}
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="btn btn-primary"
                  disabled={busy || password.length < 12}
                >
                  {busy ? "Creating..." : "Create user"}
                </button>
              </div>
            </form>
          </section>
        </div>
      )}
    </>
  );
}
