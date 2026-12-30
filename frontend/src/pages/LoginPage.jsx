import React, { useState } from "react";
import { AlertCircleIcon } from "../components/Icons.jsx";

export default function LoginPage({ onLogin, busy, error }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");

  function handleSubmit(event) {
    event.preventDefault();
    onLogin(email, password);
  }

  return (
    <main className="login-shell">
      <div className="login-frame-lines" aria-hidden="true">
        <div className="login-frame-column" />
        <svg className="login-arc-tl" viewBox="0 0 420 420" fill="none">
          <circle cx="210" cy="210" r="90" stroke="currentColor" strokeWidth="1" />
          <circle cx="210" cy="210" r="145" stroke="currentColor" strokeWidth="1" />
          <circle cx="210" cy="210" r="200" stroke="currentColor" strokeWidth="1" />
        </svg>
        <svg className="login-arc-br" viewBox="0 0 420 420" fill="none">
          <circle cx="210" cy="210" r="90" stroke="currentColor" strokeWidth="1" />
          <circle cx="210" cy="210" r="145" stroke="currentColor" strokeWidth="1" />
          <circle cx="210" cy="210" r="200" stroke="currentColor" strokeWidth="1" />
        </svg>
      </div>

      <section className="login-card" aria-label="Sign in">
        <header>
          <div className="login-brand-row">
            <div className="brand-mark">F</div>
            <span className="field-label">File Manager</span>
          </div>
          <h1 className="login-title">Welcome back</h1>
          <p className="login-subtitle">
            Sign in to access client schema validation and approval queues.
          </p>
        </header>

        {error && (
          <div className="alert alert-error" role="alert">
            <span className="alert-body">
              <AlertCircleIcon size={16} style={{ flexShrink: 0, marginTop: 2 }} />
              <span>{error}</span>
            </span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="field" style={{ gap: 14 }}>
          <label className="field">
            <span className="field-label">Email</span>
            <input
              type="email"
              className="input"
              autoComplete="username"
              placeholder="name@company.com"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              required
            />
          </label>

          <label className="field">
            <span className="field-label">Password</span>
            <input
              type="password"
              className="input"
              autoComplete="current-password"
              placeholder="Enter password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              required
            />
          </label>

          <button
            type="submit"
            className="btn btn-primary"
            style={{ width: "100%", marginTop: 4 }}
            disabled={busy}
          >
            {busy ? "Signing in..." : "Sign in"}
          </button>
        </form>

        <footer className="login-footer">
          <span>Accounts are admin-provisioned.</span>
          <span className="mono" style={{ color: "var(--text-muted)" }}>
            Client Workspace
          </span>
        </footer>
      </section>
    </main>
  );
}
