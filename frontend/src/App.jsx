import React, { useEffect, useMemo, useState } from "react";
import "./style.css";

const API = import.meta.env.VITE_API_BASE_URL?.replace(/\/$/, "") ?? "http://127.0.0.1:8000";

async function request(path, { token, ...options } = {}) {
  const headers = new Headers(options.headers || {});
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (options.body && !(options.body instanceof FormData)) headers.set("Content-Type", "application/json");
  const response = await fetch(`${API}${path}`, { ...options, headers });
  const type = response.headers.get("content-type") || "";
  const body = type.includes("application/json") ? await response.json() : await response.text();
  if (!response.ok) {
    const detail = typeof body === "object" ? body?.detail : body;
    const error = new Error(detail || `Request failed (${response.status})`);
    error.status = response.status;
    throw error;
  }
  return body;
}

function Button({ children, variant = "primary", ...props }) {
  return <button className={`button ${variant}`} {...props}>{children}</button>;
}

export default function App() {
  const [token, setToken] = useState(() => sessionStorage.getItem("access_token") || "");
  const [user, setUser] = useState(() => JSON.parse(sessionStorage.getItem("user") || "null"));
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [clients, setClients] = useState([]);
  const [clientId, setClientId] = useState("");
  const [files, setFiles] = useState([]);
  const [reviews, setReviews] = useState([]);
  const [users, setUsers] = useState([]);
  const [userModalOpen, setUserModalOpen] = useState(false);
  const [isAdmin, setIsAdmin] = useState(false);
  const [tab, setTab] = useState("files");
  const [clientName, setClientName] = useState("");
  const [clientPrefix, setClientPrefix] = useState("");
  const [newUsername, setNewUsername] = useState("");
  const [newEmail, setNewEmail] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [newRole, setNewRole] = useState("VIEWER");
  const [upload, setUpload] = useState(null);
  const [fileType, setFileType] = useState("SUBMISSION");
  const [result, setResult] = useState(null);
  const [lastUpload, setLastUpload] = useState(null);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const selectedClient = useMemo(() => clients.find(c => c.client_id === clientId), [clients, clientId]);

  function fail(err) {
    setError(err?.message || "Something went wrong.");
    setNotice("");
  }

  async function loadClients(auth = token) {
    const rows = await request("/clients", { token: auth });
    setClients(rows);
    if (!clientId && rows.length) setClientId(rows[0].client_id);
  }

  async function loadFiles(id = clientId) {
    if (!id) return;
    const path = isAdmin ? `/files/admin?client_id=${encodeURIComponent(id)}` : `/files?client_id=${encodeURIComponent(id)}&limit=100`;
    setFiles(await request(path, { token }));
  }

  async function loadReviews() {
    setReviews(await request("/reviews", { token }));
  }

  async function loadUsers() {
    const rows = await request("/users", { token });
    setUsers(rows);
    setIsAdmin(true);
    return rows;
  }

  useEffect(() => {
    if (!token) return;
    loadClients().catch(fail);
    loadReviews().catch(() => {});
    loadUsers().then(() => { if (clientId) loadFiles(clientId).catch(fail); }).catch(() => setIsAdmin(false));
  }, [token]);

  useEffect(() => {
    if (token && clientId) loadFiles(clientId).catch(fail);
  }, [token, clientId]);

  async function login(event) {
    event.preventDefault(); setBusy(true); setError("");
    try {
      const data = await request("/auth/login", { method: "POST", body: JSON.stringify({ email, password }) });
      sessionStorage.setItem("access_token", data.access_token);
      sessionStorage.setItem("user", JSON.stringify(data.user));
      setToken(data.access_token); setUser(data.user); setNotice(`Welcome, ${data.user.username}.`);
    } catch (err) { fail(err); }
    finally { setBusy(false); }
  }

  function logout() {
    sessionStorage.removeItem("access_token"); sessionStorage.removeItem("user");
    setToken(""); setUser(null); setClients([]); setFiles([]); setReviews([]); setUsers([]); setIsAdmin(false); setResult(null);
  }

  async function createClient(event) {
    event.preventDefault(); setBusy(true); setError("");
    try {
      const client = await request("/clients", { token, method: "POST", body: JSON.stringify({ client_name: clientName, client_prefix: clientPrefix }) });
      setClientName(""); setClientPrefix(""); setClientId(client.client_id);
      await loadClients(); setNotice(`Client ${client.client_name} created.`);
    } catch (err) { fail(err); }
    finally { setBusy(false); }
  }

  async function createUser(event) {
    event.preventDefault(); setBusy(true); setError("");
    try {
      const created = await request("/users", {
        token,
        method: "POST",
        body: JSON.stringify({ username: newUsername, email: newEmail, password: newPassword, role: newRole }),
      });
      setUsers(current => [created, ...current]);
      setNewUsername(""); setNewEmail(""); setNewPassword(""); setNewRole("VIEWER");
      setUserModalOpen(false);
      setNotice(`${created.role || newRole} account created for ${created.email}.`);
    } catch (err) {
      fail(err);
      const currentUsers = await loadUsers().catch(() => []);
      const existing = currentUsers.find(item => item.email.trim().toLowerCase() === newEmail.trim().toLowerCase());
      if (err.status === 409 && /username/i.test(err.message)) {
        setError("That username is already in use. Choose a unique username.");
      } else if (err.status === 409 && !existing) {
        setError("The API returned an email conflict, but this email is absent from its Admin user list. Restart the backend and check its DATABASE_URL.");
      }
    }
    finally { setBusy(false); }
  }

  async function uploadFile(event) {
    event.preventDefault();
    if (!upload || !clientId) return;
    setBusy(true); setError(""); setResult(null);
    const formElement = event.currentTarget;
    try {
      const form = new FormData(); form.append("client_id", clientId); form.append("file_type", fileType); form.append("content", upload);
      const data = await request("/files", { token, method: "POST", body: form });
      setResult(data); setLastUpload({ file_id: data.file_id, file_type: data.file_type || fileType, client_id: clientId }); setUpload(null); formElement.reset();
      await loadFiles();
      setNotice(data.message || (data.is_duplicate ? "Duplicate detected. Existing file reused." : "Upload complete."));
    } catch (err) { fail(err); }
    finally { setBusy(false); }
  }

  async function activateStandard(fileId) {
    setBusy(true); setError("");
    try {
      const data = await request(`/standards/${fileId}/activate?client_id=${encodeURIComponent(clientId)}`, { token, method: "POST" });
      setResult(data); setNotice(`Standard version ${data.version_no} is active.`); await loadFiles();
    } catch (err) { fail(err); }
    finally { setBusy(false); }
  }

  async function removeUser(account) {
    if (!window.confirm(`Remove ${account.username} (${account.email})? They will no longer be able to sign in; their audit history will remain.`)) return;
    setBusy(true); setError("");
    try {
      const updated = await request(`/users/${account.id}`, { token, method: "DELETE" });
      setUsers(current => current.map(item => item.id === updated.id ? updated : item));
      setNotice(`${updated.username} is now inactive.`);
    } catch (err) { fail(err); await loadUsers().catch(() => {}); }
    finally { setBusy(false); }
  }

  async function activateUser(account) {
    setBusy(true); setError("");
    try {
      const updated = await request(`/users/${account.id}/status`, {
        token, method: "PATCH", body: JSON.stringify({ is_active: true }),
      });
      setUsers(current => current.map(item => item.id === updated.id ? updated : item));
      setNotice(`${updated.username} is active again.`);
    } catch (err) { fail(err); }
    finally { setBusy(false); }
  }

  async function changeUserRole(account, role) {
    if (role === (account.roles?.[0] || "")) return;
    setBusy(true); setError("");
    try {
      const updated = await request(`/users/${account.id}/role`, {
        token, method: "PATCH", body: JSON.stringify({ role }),
      });
      setUsers(current => current.map(item => item.id === updated.id ? updated : item));
      setNotice(`${updated.username}'s role is now ${role}.`);
    } catch (err) { fail(err); await loadUsers().catch(() => {}); }
    finally { setBusy(false); }
  }

  async function permanentlyDeleteUser(account) {
    if (!window.confirm(`Permanently delete ${account.username} (${account.email})? The account will be removed. Review and audit history will remain without this user's account attribution.`)) return;
    setBusy(true); setError("");
    try {
      await request(`/users/${account.id}/permanent`, { token, method: "DELETE" });
      setUsers(current => current.filter(item => item.id !== account.id));
      setNotice(`${account.username} was permanently deleted.`);
    } catch (err) { fail(err); await loadUsers().catch(() => {}); }
    finally { setBusy(false); }
  }

  async function deleteFile(file) {
    const confirmed = window.confirm(`Delete ${file.filename} from B2 and remove its extracted rows? The database metadata and audit history will remain.`);
    if (!confirmed) return;
    setBusy(true); setError("");
    try {
      await request(`/files/${file.file_id}?client_id=${encodeURIComponent(file.client_id)}`, { token, method: "DELETE" });
      setNotice(`Deleted ${file.filename} from storage.`);
      if (lastUpload?.file_id === file.file_id) { setLastUpload(null); setResult(null); }
      await loadFiles(file.client_id);
    } catch (err) { fail(err); }
    finally { setBusy(false); }
  }

  async function validateFile(fileId) {
    setBusy(true); setError(""); setResult(null);
    try {
      const data = await request("/validations", { token, method: "POST", body: JSON.stringify({ client_id: clientId, file_id: fileId }) });
      setResult(data); setNotice(`Validation finished: ${data.overall_status}.`); await loadReviews().catch(() => {});
    } catch (err) { fail(err); }
    finally { setBusy(false); }
  }

  async function decide(review, decision) {
    setBusy(true); setError("");
    try {
      const body = {
        review_id: review.review_id,
        validation_run_id: review.validation_run_id,
        client_id: review.client_id,
        file_id: review.file_id,
        standard_version_id: review.standard_version_id,
        expected_current_file_id: review.expected_current_file_id,
        decision,
        decision_reason: decision === "APPROVED" ? "Approved in the review workspace." : "Rejected in the review workspace.",
      };
      const data = await request(`/reviews/${review.review_id}/decision`, { token, method: "POST", body: JSON.stringify(body) });
      setResult(data); setNotice(`Review ${decision.toLowerCase()}: ${data.review_status}.`); await loadReviews();
      if (review.client_id === clientId) await loadFiles();
    } catch (err) { fail(err); }
    finally { setBusy(false); }
  }

  if (!token) return (
    <main className="login-page">
      <section className="login-card">
        <div className="brand-mark">F</div>
        <p className="eyebrow">FILE MANAGER</p>
        <h1>Welcome back</h1>
        <p className="muted">Sign in to manage client files and validation reviews.</p>
        {error && <div className="alert error">{error}</div>}
        <form onSubmit={login} className="stack">
          <label>Email<input type="email" autoComplete="username" value={email} onChange={e => setEmail(e.target.value)} required /></label>
          <label>Password<input type="password" autoComplete="current-password" value={password} onChange={e => setPassword(e.target.value)} required /></label>
          <Button disabled={busy}>{busy ? "Signing in" : "Sign in"}</Button>
        </form>
        <p className="tiny muted login-foot">Accounts are created by an administrator.</p>
      </section>
    </main>
  );

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <a className="brand" href="#top"><span className="brand-mark small">F</span><span>File Manager<small>CLIENT WORKSPACE</small></span></a>
        <div className="side-label">WORKSPACE</div>
        <button className={`nav-item ${tab === "files" ? "active" : ""}`} onClick={() => setTab("files")}><span>?</span> Files & validation</button>
        <button className={`nav-item ${tab === "reviews" ? "active" : ""}`} onClick={() => { setTab("reviews"); loadReviews().catch(fail); }}><span>R</span> Review queue <b>{reviews.length}</b></button>
        {isAdmin && <button className={`nav-item ${tab === "users" ? "active" : ""}`} onClick={() => { setTab("users"); loadUsers().catch(fail); }}><span>U</span> User management <b>{users.length}</b></button>}
        <div className="side-bottom"><span className="avatar">{user?.username?.[0]?.toUpperCase() || "U"}</span><span className="user-meta"><strong>{user?.username}</strong><small>{user?.email}</small></span><button className="logout" onClick={logout} title="Sign out">?</button></div>
      </aside>

      <main className="main-area" id="top">
        <header className="topbar"><div><span className="crumb">Workspace</span><span className="slash">/</span><strong>{tab === "files" ? "Files & validation" : tab === "reviews" ? "Review queue" : "User management"}</strong></div><span className="secure-pill"><i /> Secure session</span></header>
        <div className="content-wrap">
          {error && <div className="alert error" role="alert"><span>{error}</span><button onClick={() => setError("")}></button></div>}
          {notice && <div className="alert success" role="status"><span>{notice}</span><button onClick={() => setNotice("")}></button></div>}

          {tab === "files" ? <>
            <section className="page-heading"><div><p className="eyebrow">CLIENT OPERATIONS</p><h1>Files & validation</h1><p className="muted">Upload standards and submissions, then review validation results.</p></div><Button variant="subtle" onClick={() => { loadClients().catch(fail); loadFiles().catch(fail); }}>? Refresh</Button></section>
            <section className="panel client-panel">
              <div className="panel-heading"><div><h2>Client workspace</h2><p>Select the client whose files you want to manage.</p></div><span className="step-badge">01</span></div>
              <div className="client-row"><label className="grow">Active client<select value={clientId} onChange={e => setClientId(e.target.value)}><option value="">Choose a client</option>{clients.map(c => <option key={c.client_id} value={c.client_id}>{c.client_name}  {c.client_prefix}</option>)}</select></label><div className="client-id"><span>CLIENT ID</span><code>{clientId || ""}</code></div></div>
              <details className="create-client"><summary>+ Create a client</summary><form onSubmit={createClient} className="create-grid"><label>Client name<input value={clientName} onChange={e => setClientName(e.target.value)} required maxLength={150} placeholder="Example Client" /></label><label>Unique prefix<input value={clientPrefix} onChange={e => setClientPrefix(e.target.value.toUpperCase())} required maxLength={30} placeholder="EXAMPLE" /></label><Button disabled={busy}>Create client</Button></form></details>
            </section>

            <div className="two-col">
              <section className="panel upload-panel"><div className="panel-heading"><div><h2>Upload a file</h2><p>CSV and Excel workbooks are supported. Filename must start with {selectedClient?.client_prefix || "the client prefix"}_. Use the existing Standard filename for Standard versions; use Submission for a different filename.</p></div><span className="step-badge">02</span></div>
                <form onSubmit={uploadFile} className="stack">
                  <label>File purpose<select value={fileType} onChange={e => setFileType(e.target.value)}><option value="SUBMISSION">Client submission</option><option value="STANDARD">Standard template</option></select></label>
                  <label className="file-drop"><span className="upload-icon">?</span><strong>{upload?.name || "Choose a CSV or Excel file"}</strong><small>CSV or XLSX  up to configured upload limit</small><input type="file" accept=".csv,.xlsx" onChange={e => setUpload(e.target.files?.[0] || null)} required /></label>
                  <Button disabled={busy || !clientId || !upload}>{busy ? "Working" : "Upload file"}</Button>
                </form>
              </section>
              <section className="panel result-panel"><div className="panel-heading"><div><h2>Latest result</h2><p>Upload, validation, activation, or review response.</p></div><span className="result-dot" /></div>
                {result ? <pre className="result-json">{JSON.stringify(result, null, 2)}</pre> : <div className="empty-state compact"><span>?</span><strong>No result yet</strong><p>Actions and validation findings will appear here.</p></div>}
                {lastUpload && lastUpload.file_type === "SUBMISSION" && <Button variant="small" disabled={busy || lastUpload.client_id !== clientId || lastUpload.file_id !== result?.file_id} onClick={() => validateFile(lastUpload.file_id)}>Validate uploaded submission</Button>}
                {lastUpload && lastUpload.file_type === "STANDARD" && <Button variant="small" disabled={busy || lastUpload.client_id !== clientId || lastUpload.file_id !== result?.file_id} onClick={() => activateStandard(lastUpload.file_id)}>Activate uploaded standard</Button>}
              </section>
            </div>

            <section className="panel files-panel"><div className="panel-heading"><div><h2>Client files</h2><p>{selectedClient ? `Files saved for ${selectedClient.client_name}.` : "Choose a client to view files."}</p></div><span className="count-pill">{files.length} files</span></div>
              {!clientId ? <div className="empty-state"><span>?</span><strong>Select a client</strong><p>Choose or create a client to get started.</p></div> : files.length === 0 ? <div className="empty-state"><span>?</span><strong>No files uploaded yet</strong><p>Upload a Standard or Submission file. The filename must start with this client's prefix.</p></div> : <div className="table-scroll"><table><thead><tr><th>File</th><th>Type</th><th>Status</th><th>Uploaded</th><th>Actions</th></tr></thead><tbody>{files.map(f => <tr key={f.file_id}><td><div className="file-name"><span className="file-icon">{f.file_format === "CSV" ? "CSV" : "XLS"}</span><span><strong>{f.filename}</strong><small>{f.file_id.slice(0, 8)}</small></span></div></td><td><span className={`type-tag ${f.file_type.toLowerCase()}`}>{f.file_type}</span></td><td>{f.file_status}</td><td>{new Date(f.uploaded_at).toLocaleString()}</td><td><div className="row-actions">{f.file_type === "STANDARD" && <Button variant="small" disabled={busy} onClick={() => activateStandard(f.file_id)}>Activate</Button>}{f.file_type === "SUBMISSION" && <Button variant="small" disabled={busy} onClick={() => validateFile(f.file_id)}>Validate</Button>}{isAdmin && <Button variant="small danger" disabled={busy} onClick={() => deleteFile(f)}>Delete</Button>}<a className="text-link" href={`${API}/files/${f.file_id}/download?client_id=${encodeURIComponent(clientId)}`} onClick={async e => { e.preventDefault(); try { const response = await fetch(`${API}/files/${f.file_id}/download?client_id=${encodeURIComponent(clientId)}`, { headers: { Authorization: `Bearer ${token}` } }); if (!response.ok) throw new Error("Download failed"); const blob = await response.blob(); const url = URL.createObjectURL(blob); const a = document.createElement("a"); a.href = url; a.download = f.filename; a.click(); URL.revokeObjectURL(url); } catch (err) { fail(err); } }}>Download</a></div></td></tr>)}</tbody></table></div>}
            </section>
          </> : tab === "reviews" ? <>
            <section className="page-heading"><div><p className="eyebrow">QUALITY CONTROL</p><h1>Review queue</h1><p className="muted">Review validation candidates and record a decision.</p></div><Button variant="subtle" onClick={() => loadReviews().catch(fail)}>? Refresh</Button></section>
            <section className="panel files-panel"><div className="panel-heading"><div><h2>Pending reviews</h2><p>Approval activates the candidate version. Rejection keeps it inactive.</p></div><span className="count-pill">{reviews.length} items</span></div>
              {reviews.length === 0 ? <div className="empty-state"><span>?</span><strong>Queue is clear</strong><p>Validated submissions that need a decision will appear here.</p></div> : <div className="review-list">{reviews.map(r => <article className="review-card" key={r.review_id}><div className="review-icon">?</div><div className="review-info"><div className="review-title"><strong>Submission {r.file_id.slice(0, 8)}</strong><span className={`status-tag ${r.review_status.toLowerCase()}`}>{r.review_status.replaceAll("_", " ")}</span></div><p>Client <code>{r.client_id.slice(0, 8)}</code>  Validation <code>{r.validation_run_id.slice(0, 8)}</code></p><small>Created {new Date(r.created_at).toLocaleString()}</small></div>{r.review_status === "PENDING_REVIEW" && <div className="review-actions"><Button variant="reject" disabled={busy} onClick={() => decide(r, "REJECTED")}>Reject</Button><Button disabled={busy} onClick={() => decide(r, "APPROVED")}>Approve & activate</Button></div>}</article>)}</div>}
            </section>
          </> : <>
            <section className="page-heading"><div><p className="eyebrow">ADMINISTRATION</p><h1>User management</h1><p className="muted">Manage account status and roles, and create users.</p></div><div className="row-actions"><Button onClick={() => { setError(""); setUserModalOpen(true); }}>Add user</Button><Button variant="subtle" onClick={() => loadUsers().catch(fail)}>Refresh</Button></div></section>
            {userModalOpen && <div className="modal-backdrop" onMouseDown={event => { if (event.target === event.currentTarget && !busy) setUserModalOpen(false); }}><section className="modal-card" role="dialog" aria-modal="true" aria-labelledby="add-user-title"><div className="modal-head"><div><h2 id="add-user-title">Add a user</h2><p>The password is stored as a secure hash and is never shown in the directory.</p></div><button className="modal-close" type="button" aria-label="Close" disabled={busy} onClick={() => setUserModalOpen(false)}>X</button></div>
              <form onSubmit={createUser} className="user-create-grid">
                <label>Username<input value={newUsername} onChange={e => { setNewUsername(e.target.value); setError(""); }} maxLength={100} required /></label>
                <label>Email<input type="email" value={newEmail} onChange={e => { setNewEmail(e.target.value); setError(""); }} maxLength={255} required /></label>
                <label>Role<select value={newRole} onChange={e => { setNewRole(e.target.value); setError(""); }}><option value="VIEWER">Viewer</option><option value="REVIEWER">Reviewer</option><option value="ADMIN">Admin</option></select></label>
                <label>Temporary password<input type="password" autoComplete="new-password" minLength={12} maxLength={128} value={newPassword} onChange={e => { setNewPassword(e.target.value); setError(""); }} required /></label>
                <div className="modal-actions"><Button type="button" variant="subtle" disabled={busy} onClick={() => setUserModalOpen(false)}>Cancel</Button><Button disabled={busy || newPassword.length < 12}>{busy ? "Creating" : "Create user"}</Button></div>
              </form>
              <p className="tiny muted">Choose a username not already in use. Use a unique password of at least 12 characters and share it securely with the user.</p>
            </section></div>}
            <section className="panel files-panel"><div className="panel-heading"><div><h2>Users</h2><p>Administrator access is limited to this page and its API endpoints.</p></div><span className="count-pill">{users.length} accounts</span></div>
              {users.length === 0 ? <div className="empty-state"><strong>No users found</strong></div> : <div className="table-scroll"><table><thead><tr><th>USER</th><th>EMAIL</th><th>ROLE</th><th>STATUS</th><th>CREATED</th><th>ACTIONS</th></tr></thead><tbody>{users.map(u => { const selectedRole = u.roles?.includes("ADMIN") ? "ADMIN" : u.roles?.includes("REVIEWER") ? "REVIEWER" : "VIEWER"; return <tr key={u.id}><td><strong>{u.username}</strong></td><td>{u.email}</td><td><select aria-label={`Role for ${u.username}`} value={selectedRole} disabled={busy || u.id === user?.id} onChange={event => changeUserRole(u, event.target.value)}><option value="VIEWER">Viewer</option><option value="REVIEWER">Reviewer</option><option value="ADMIN">Admin</option></select></td><td>{u.is_active ? <span className="active-label">Active</span> : <Button variant="small" disabled={busy || u.id === user?.id} onClick={() => activateUser(u)}>Inactive - Activate</Button>}</td><td>{new Date(u.created_at).toLocaleString()}</td><td><div className="row-actions">{u.id === user?.id ? <span>Current account</span> : <><Button variant="small danger" disabled={busy || !u.is_active} onClick={() => removeUser(u)}>Deactivate</Button><Button variant="small danger" disabled={busy} onClick={() => permanentlyDeleteUser(u)}>Delete permanently</Button></>}</div></td></tr>; })}</tbody></table></div>}
            </section>
          </>}
          <footer className="footer">Client File Validation <span></span> Private file storage</footer>
        </div>
      </main>
    </div>
  );
}
