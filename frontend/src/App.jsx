import React, { useEffect, useMemo, useState } from "react";
import "./style.css";
import { apiRequest } from "./api/client.js";
import { AlertCircleIcon, CheckCircle2Icon, XIcon } from "./components/Icons.jsx";
import Sidebar from "./components/Sidebar.jsx";
import AuditPage from "./pages/AuditPage.jsx";
import FilesPage from "./pages/FilesPage.jsx";
import LoginPage from "./pages/LoginPage.jsx";
import ReviewPage from "./pages/ReviewPage.jsx";
import UsersPage from "./pages/UsersPage.jsx";

const TAB_TITLES = {
  files: "Files & validation",
  reviews: "Review queue",
  users: "User management",
  audit: "Audit trail",
};

export default function App() {
  const [token, setToken] = useState(() => sessionStorage.getItem("access_token") || "");
  const [user, setUser] = useState(() => JSON.parse(sessionStorage.getItem("user") || "null"));
  const [clients, setClients] = useState([]);
  const [clientId, setClientId] = useState("");
  const [files, setFiles] = useState([]);
  const [reviews, setReviews] = useState([]);
  const [users, setUsers] = useState([]);
  const [auditEvents, setAuditEvents] = useState([]);
  const [isAdmin, setIsAdmin] = useState(false);
  const [tab, setTab] = useState("files");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [diagnostics, setDiagnostics] = useState(null);
  const [busy, setBusy] = useState(false);

  const selectedClient = useMemo(
    () => clients.find((client) => client.client_id === clientId) || null,
    [clients, clientId]
  );

  function fail(err) {
    setError(err?.message || "Something went wrong.");
    setDiagnostics(err?.diagnostics || null);
    setNotice("");
  }

  function clearAlerts() {
    setError("");
    setDiagnostics(null);
    setNotice("");
  }

  async function loadClients(auth = token) {
    const rows = await apiRequest("/clients", { token: auth });
    setClients(rows);
    if (!clientId && rows.length) {
      setClientId(rows[0].client_id);
    }
    return rows;
  }

  async function loadFiles(id = clientId, adminFlag = isAdmin) {
    if (!id) return;
    const path = adminFlag
      ? `/files/admin?client_id=${encodeURIComponent(id)}`
      : `/files?client_id=${encodeURIComponent(id)}&limit=100`;
    setFiles(await apiRequest(path, { token }));
  }

  async function loadReviews() {
    setReviews(await apiRequest("/reviews", { token }));
  }

  async function loadUsers() {
    const rows = await apiRequest("/users", { token });
    setUsers(rows);
    setIsAdmin(true);
    return rows;
  }

  async function loadAuditEvents() {
    const rows = await apiRequest("/reviews/audit?limit=150", { token });
    setAuditEvents(rows);
    return rows;
  }

  useEffect(() => {
    if (!token) return;
    loadClients().catch(fail);
    loadReviews().catch(() => {});
    loadUsers()
      .then(() => {
        loadAuditEvents().catch(() => {});
        if (clientId) loadFiles(clientId, true).catch(fail);
      })
      .catch(() => setIsAdmin(false));
  }, [token]);

  useEffect(() => {
    if (token && clientId) {
      loadFiles(clientId, isAdmin).catch(fail);
    }
  }, [token, clientId, isAdmin]);

  async function handleLogin(email, password) {
    setBusy(true);
    clearAlerts();
    try {
      const data = await apiRequest("/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      sessionStorage.setItem("access_token", data.access_token);
      sessionStorage.setItem("user", JSON.stringify(data.user));
      setToken(data.access_token);
      setUser(data.user);
      setNotice(`Welcome, ${data.user.username}.`);
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  }

  function handleLogout() {
    sessionStorage.removeItem("access_token");
    sessionStorage.removeItem("user");
    setToken("");
    setUser(null);
    setClients([]);
    setClientId("");
    setFiles([]);
    setReviews([]);
    setUsers([]);
    setAuditEvents([]);
    setIsAdmin(false);
    setTab("files");
    clearAlerts();
  }

  async function handleCreateClient(clientName, clientPrefix) {
    setBusy(true);
    clearAlerts();
    try {
      const created = await apiRequest("/clients", {
        token,
        method: "POST",
        body: JSON.stringify({ client_name: clientName, client_prefix: clientPrefix }),
      });
      setClientId(created.client_id);
      await loadClients();
      setNotice(`Client ${created.client_name} (${created.client_prefix}_) created.`);
      return true;
    } catch (err) {
      fail(err);
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function handleUploadFile(fileObj) {
    if (!fileObj || !clientId) return false;
    setBusy(true);
    clearAlerts();
    try {
      const form = new FormData();
      form.append("client_id", clientId);
      form.append("content", fileObj);
      const data = await apiRequest("/files", { token, method: "POST", body: form });
      await Promise.all([
        loadFiles(clientId, isAdmin),
        loadReviews().catch(() => {}),
        isAdmin ? loadAuditEvents().catch(() => {}) : Promise.resolve(),
      ]);
      setNotice(data.message || "Upload complete.");
      return true;
    } catch (err) {
      fail(err);
      await Promise.all([
        loadFiles(clientId, isAdmin).catch(() => {}),
        isAdmin ? loadAuditEvents().catch(() => {}) : Promise.resolve(),
      ]);
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteFile(file) {
    const confirmation = `Delete ${file.filename} from storage and remove its extracted rows? Same-structure file metadata will be removed; schema-defining metadata is preserved.`;
    if (!window.confirm(confirmation)) return;
    setBusy(true);
    clearAlerts();
    try {
      await apiRequest(
        `/files/${file.file_id}?client_id=${encodeURIComponent(file.client_id)}`,
        { token, method: "DELETE" }
      );
      setNotice(`Permanently deleted ${file.filename} from storage.`);
      await Promise.all([
        loadFiles(file.client_id, isAdmin),
        isAdmin ? loadAuditEvents().catch(() => {}) : Promise.resolve(),
      ]);
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  }

  async function handleDecideReview(review, decision, reason, transformations) {
    setBusy(true);
    clearAlerts();
    try {
      const body = {
        review_id: review.review_id,
        validation_run_id: review.validation_run_id,
        client_id: review.client_id,
        file_id: review.file_id,
        standard_version_id: review.standard_version_id,
        expected_current_file_id: review.expected_current_file_id,
        decision,
        decision_reason:
          reason?.trim() ||
          (decision === "APPROVED"
            ? "Approved in the review workspace."
            : "Rejected in the review workspace."),
        ...(decision === "APPROVED" && transformations
          ? { transformations }
          : {}),
      };
      await apiRequest(`/reviews/${review.review_id}/decision`, {
        token,
        method: "POST",
        body: JSON.stringify(body),
      });
      setNotice(
        decision === "REJECTED"
          ? "Changes rejected. The uploaded file was removed from storage."
          : "Changes accepted. The client schema and column transformations were saved and the file was processed."
      );
      await Promise.all([
        loadReviews(),
        review.client_id === clientId ? loadFiles(clientId, isAdmin) : Promise.resolve(),
        isAdmin ? loadAuditEvents().catch(() => {}) : Promise.resolve(),
      ]);
      return true;
    } catch (err) {
      fail(err);
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function handleRetryActivate(review) {
    setBusy(true);
    clearAlerts();
    try {
      await apiRequest(`/reviews/${review.review_id}/activate`, {
        token,
        method: "POST",
      });
      setNotice("Activation succeeded and the file was processed.");
      await Promise.all([
        loadReviews(),
        review.client_id === clientId ? loadFiles(clientId, isAdmin) : Promise.resolve(),
      ]);
    } catch (err) {
      if (err.status === 409) {
        try {
          await loadReviews();
        } catch (refreshError) {
          fail(
            new Error(
              `${err.message} (Could not refresh the review queue: ${refreshError.message})`
            )
          );
          return;
        }
      }
      fail(err);
    } finally {
      setBusy(false);
    }
  }

  async function handleCreateUser({ username, email, role, password }) {
    setBusy(true);
    clearAlerts();
    try {
      const created = await apiRequest("/users", {
        token,
        method: "POST",
        body: JSON.stringify({ username, email, role, password }),
      });
      setUsers((prev) => [created, ...prev]);
      setNotice(`${role} account created for ${created.email}.`);
      return true;
    } catch (err) {
      fail(err);
      const currentUsers = await loadUsers().catch(() => []);
      const existing = currentUsers.find(
        (item) => item.email.trim().toLowerCase() === email.trim().toLowerCase()
      );
      if (err.status === 409 && /username/i.test(err.message)) {
        setError("That username is already in use. Choose a unique username.");
      } else if (err.status === 409 && !existing) {
        setError(
          "The API returned an email conflict, but this email is absent from the Admin directory. Restart the backend and check its DATABASE_URL."
        );
      }
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function handleChangeUserRole(account, role) {
    if (role === (account.roles?.[0] || "")) return;
    setBusy(true);
    clearAlerts();
    try {
      const updated = await apiRequest(`/users/${account.id}/role`, {
        token,
        method: "PATCH",
        body: JSON.stringify({ role }),
      });
      setUsers((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
      setNotice(`${updated.username}'s role is now ${role}.`);
    } catch (err) {
      fail(err);
      await loadUsers().catch(() => {});
    } finally {
      setBusy(false);
    }
  }

  async function handleActivateUser(account) {
    setBusy(true);
    clearAlerts();
    try {
      const updated = await apiRequest(`/users/${account.id}/status`, {
        token,
        method: "PATCH",
        body: JSON.stringify({ is_active: true }),
      });
      setUsers((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
      setNotice(`${updated.username} is active again.`);
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  }

  async function handleDeactivateUser(account) {
    if (
      !window.confirm(
        `Deactivate ${account.username} (${account.email})? They will no longer be able to sign in; audit history will remain.`
      )
    ) {
      return;
    }
    setBusy(true);
    clearAlerts();
    try {
      const updated = await apiRequest(`/users/${account.id}`, {
        token,
        method: "DELETE",
      });
      setUsers((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
      setNotice(`${updated.username} is now inactive.`);
    } catch (err) {
      fail(err);
      await loadUsers().catch(() => {});
    } finally {
      setBusy(false);
    }
  }

  async function handlePermanentDeleteUser(account) {
    if (
      !window.confirm(
        `Permanently delete ${account.username} (${account.email})? Review and audit history will remain without this user's attribution.`
      )
    ) {
      return;
    }
    setBusy(true);
    clearAlerts();
    try {
      await apiRequest(`/users/${account.id}/permanent`, {
        token,
        method: "DELETE",
      });
      setUsers((prev) => prev.filter((item) => item.id !== account.id));
      setNotice(`${account.username} was permanently deleted.`);
    } catch (err) {
      fail(err);
      await loadUsers().catch(() => {});
    } finally {
      setBusy(false);
    }
  }

  if (!token) {
    return <LoginPage onLogin={handleLogin} busy={busy} error={error} />;
  }

  const pendingReviewCount = reviews.filter(
    (item) => item.review_status === "PENDING_REVIEW"
  ).length;

  return (
    <div className="app-shell">
      <Sidebar
        tab={tab}
        onSelectTab={(nextTab) => {
          setTab(nextTab);
          clearAlerts();
          if (nextTab === "reviews") loadReviews().catch(fail);
          if (nextTab === "users") loadUsers().catch(fail);
          if (nextTab === "audit") loadAuditEvents().catch(fail);
        }}
        pendingReviewCount={pendingReviewCount}
        isAdmin={isAdmin}
        user={user}
        onLogout={handleLogout}
      />

      <main className="main-workspace">
        <header className="topbar">
          <div className="topbar-inner">
            <div className="breadcrumbs">
              <span>File Manager</span>
              <span style={{ color: "var(--text-muted)" }}>/</span>
              <strong>{TAB_TITLES[tab]}</strong>
            </div>
            <div className="session-pill">
              <span className="session-dot" aria-hidden="true" />
              <span>
                {isAdmin ? "Admin" : user?.username || "Session"} · {user?.email}
              </span>
            </div>
          </div>
        </header>

        <div className="workspace-content">
          {error && (
            <div className="alert alert-error" role="alert">
              <div className="alert-body">
                <AlertCircleIcon size={16} style={{ flexShrink: 0, marginTop: 2 }} />
                <div>
                  <div>{error}</div>
                  {diagnostics?.candidates?.length > 0 && (
                    <ul className="diagnostics-list">
                      {diagnostics.candidates.slice(0, 4).map((candidate, idx) => (
                        <li key={idx}>
                          <span className="mono">
                            {candidate.sheet_name ? `${candidate.sheet_name} ` : ""}
                            {candidate.cell_range}
                          </span>
                          {candidate.reason ? ` — ${candidate.reason}` : ""}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>
              <button
                type="button"
                className="btn-ghost"
                aria-label="Dismiss error"
                onClick={() => {
                  setError("");
                  setDiagnostics(null);
                }}
              >
                <XIcon size={14} />
              </button>
            </div>
          )}

          {notice && (
            <div className="alert alert-success" role="status">
              <div className="alert-body">
                <CheckCircle2Icon size={16} style={{ flexShrink: 0, marginTop: 2 }} />
                <span>{notice}</span>
              </div>
              <button
                type="button"
                className="btn-ghost"
                aria-label="Dismiss notice"
                onClick={() => setNotice("")}
              >
                <XIcon size={14} />
              </button>
            </div>
          )}

          {tab === "files" && (
            <FilesPage
              token={token}
              clients={clients}
              clientId={clientId}
              onSelectClient={setClientId}
              selectedClient={selectedClient}
              files={files}
              isAdmin={isAdmin}
              busy={busy}
              onCreateClient={handleCreateClient}
              onUploadFile={handleUploadFile}
              onDeleteFile={handleDeleteFile}
              onRefresh={() => {
                loadClients().catch(fail);
                if (clientId) loadFiles(clientId, isAdmin).catch(fail);
              }}
              onError={fail}
            />
          )}

          {tab === "reviews" && (
            <ReviewPage
              token={token}
              clients={clients}
              reviews={reviews}
              busy={busy}
              onDecide={handleDecideReview}
              onRetryActivate={handleRetryActivate}
              onRefresh={() => loadReviews().catch(fail)}
            />
          )}

          {tab === "users" && isAdmin && (
            <UsersPage
              currentUser={user}
              users={users}
              busy={busy}
              onCreateUser={handleCreateUser}
              onChangeRole={handleChangeUserRole}
              onActivateUser={handleActivateUser}
              onDeactivateUser={handleDeactivateUser}
              onPermanentDeleteUser={handlePermanentDeleteUser}
              onRefresh={() => loadUsers().catch(fail)}
            />
          )}

          {tab === "audit" && isAdmin && (
            <AuditPage
              clients={clients}
              events={auditEvents}
              busy={busy}
              onRefresh={() => loadAuditEvents().catch(fail)}
            />
          )}
        </div>

        <footer className="workspace-footer">
          <span>Client File Validation Workspace</span>
          <span>Private bucket storage &amp; append-only audit log</span>
        </footer>
      </main>
    </div>
  );
}
