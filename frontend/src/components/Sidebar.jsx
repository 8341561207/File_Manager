import React, { useState } from "react";
import {
  ChevronLeftIcon,
  FolderIcon,
  GitPullRequestIcon,
  LogOutIcon,
  MenuIcon,
  ScrollTextIcon,
  UsersIcon,
} from "./Icons.jsx";

export default function Sidebar({
  tab,
  onSelectTab,
  pendingReviewCount,
  isAdmin,
  user,
  onLogout,
}) {
  const [drawerOpen, setDrawerOpen] = useState(false);

  const navItems = [
    { id: "files", label: "Files & validation", icon: FolderIcon },
    {
      id: "reviews",
      label: "Review queue",
      icon: GitPullRequestIcon,
      badge: pendingReviewCount,
    },
    ...(isAdmin
      ? [
          { id: "users", label: "User management", icon: UsersIcon },
          { id: "audit", label: "Audit trail", icon: ScrollTextIcon },
        ]
      : []),
  ];

  function selectAndCollapse(id) {
    onSelectTab(id);
    setDrawerOpen(false);
  }

  const initial = user?.username?.[0]?.toUpperCase() || "U";

  return (
    <>
      <aside className="nav-rail" aria-label="Primary navigation rail">
        <div className="nav-rail-top">
          <button
            type="button"
            className="btn-icon"
            title="Expand navigation"
            aria-label="Expand navigation menu"
            aria-expanded={drawerOpen}
            onClick={() => setDrawerOpen(true)}
          >
            <MenuIcon size={16} />
          </button>

          <nav className="nav-rail-links">
            {navItems.map((item) => {
              const Icon = item.icon;
              return (
                <button
                  key={item.id}
                  type="button"
                  title={
                    item.badge
                      ? `${item.label} (${item.badge} pending)`
                      : item.label
                  }
                  aria-label={item.label}
                  aria-current={tab === item.id ? "page" : undefined}
                  className={`rail-link ${tab === item.id ? "active" : ""}`}
                  onClick={() => selectAndCollapse(item.id)}
                >
                  <Icon size={16} />
                  {item.id === "reviews" && item.badge > 0 && (
                    <span className="rail-pending-dot" aria-hidden="true" />
                  )}
                </button>
              );
            })}
          </nav>
        </div>

        <div className="nav-rail-bottom">
          <div
            className="avatar-badge"
            title={`${user?.username || "User"} (${user?.email || ""})`}
          >
            {initial}
          </div>
          <button
            type="button"
            className="btn-ghost"
            title="Sign out"
            aria-label="Sign out"
            onClick={onLogout}
          >
            <LogOutIcon size={15} />
          </button>
        </div>
      </aside>

      {drawerOpen && (
        <>
          <div
            className="drawer-backdrop"
            onClick={() => setDrawerOpen(false)}
          />
          <aside className="nav-drawer" aria-label="Expanded navigation">
            <div>
              <div className="nav-drawer-header">
                <div className="nav-drawer-brand">
                  <span className="brand-mark brand-mark-solid">F</span>
                  <span>File Manager</span>
                </div>
                <button
                  type="button"
                  className="btn-ghost"
                  aria-label="Collapse navigation menu"
                  onClick={() => setDrawerOpen(false)}
                >
                  <ChevronLeftIcon size={16} />
                </button>
              </div>

              <nav className="nav-drawer-links">
                {navItems.map((item) => {
                  const Icon = item.icon;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      className={`drawer-link ${tab === item.id ? "active" : ""}`}
                      onClick={() => selectAndCollapse(item.id)}
                    >
                      <span className="drawer-link-label">
                        <Icon size={16} />
                        <span>{item.label}</span>
                      </span>
                      {typeof item.badge === "number" && (
                        <span
                          className={`badge ${
                            item.badge > 0 ? "badge-warning" : "badge-neutral"
                          }`}
                          style={{ padding: "1px 7px", fontSize: 11 }}
                        >
                          {item.badge}
                        </span>
                      )}
                    </button>
                  );
                })}
              </nav>
            </div>

            <div className="nav-drawer-footer">
              <div className="user-chip">
                <span className="avatar-badge">{initial}</span>
                <div className="user-chip-text">
                  <p className="user-chip-name">{user?.username || "User"}</p>
                  <p className="user-chip-email">{user?.email || ""}</p>
                </div>
              </div>
              <button
                type="button"
                className="btn-ghost"
                title="Sign out"
                aria-label="Sign out"
                onClick={onLogout}
              >
                <LogOutIcon size={15} />
              </button>
            </div>
          </aside>
        </>
      )}
    </>
  );
}
