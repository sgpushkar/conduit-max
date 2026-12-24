import { ReactNode, useState } from "react";
import { Shield, Github, LogOut, PanelLeftClose, PanelLeftOpen } from "lucide-react";
import { Me, logout } from "../lib/api";

interface NavbarProps {
  user: Me | null | undefined;
  onOpenAuth: () => void;
  onUserUpdate: () => void;
  children?: ReactNode;
  runtime?: string;
}

export default function Navbar({ user, onOpenAuth, onUserUpdate, children, runtime }: NavbarProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [hidden, setHidden] = useState(() => localStorage.getItem("sidebar") === "hidden");
  const toggle = () => {
    localStorage.setItem("sidebar", hidden ? "shown" : "hidden");
    setHidden(!hidden);
  };

  const handleLogout = async () => {
    setBusy(true);
    setError("");
    try {
      await logout();
      onUserUpdate();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign out failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <aside className={hidden ? "navbar collapsed" : "navbar"} id="top-nav">
      <div className="nav-brand">
        <div className="brand-icon">
          <Shield size={14} />
        </div>
        <div className="brand-title">CONDUIT</div>
        <button type="button" className="nav-toggle" onClick={toggle} aria-expanded={!hidden} aria-controls="top-nav"
          aria-label={hidden ? "Show sidebar" : "Hide sidebar"} title={hidden ? "Show sidebar" : "Hide sidebar"}>
          {hidden ? <PanelLeftOpen size={18} /> : <PanelLeftClose size={18} />}
        </button>
        <span className="brand-badge">Security console</span>
      </div>

      {children && <div className="nav-switch-slot">{children}</div>}

      <div className="nav-footer">
        {runtime && (
          <div className="runtime" aria-label="Runtime observations">
            <span className="status-dot" style={{ background: runtime.startsWith("Worker") ? "var(--emerald)" : "var(--amber)" }} />
            <span>{runtime}</span>
          </div>
        )}
        <div className="nav-center">
          <div className="status-pill" title="Current session">
            <span>{user?.has_token ? "GitHub connected" : user?.demo ? "Demo session" : user ? "Guest session" : "Signed out"}</span>
          </div>
        </div>

        <div className="nav-actions">
          {error && (
            <span role="alert" style={{ color: "var(--crimson)", fontSize: "12px", marginRight: 8 }}>
              {error}
            </span>
          )}
          {user?.has_token ? (
            <div className="btn-secondary" style={{ padding: "5px 12px", fontSize: "12px", gap: 8 }}>
              {user.avatar_url ? (
                <img
                  src={user.avatar_url}
                  alt={user.login}
                  style={{ width: 18, height: 18, borderRadius: "50%", objectFit: "cover" }}
                />
              ) : (
                <Github size={13} color="var(--emerald)" />
              )}
              <span style={{ fontWeight: 600 }}>{user.login}</span>
              <button
                onClick={handleLogout}
                disabled={busy}
                title="Sign out"
                style={{ color: "var(--fg-dim)", display: "flex", alignItems: "center", padding: 2, marginLeft: 2 }}
              >
                <LogOut size={12} />
              </button>
            </div>
          ) : (
            <>
            <button
              className="btn-secondary btn-github"
              onClick={onOpenAuth}
              id="btn-connect-github"
              style={{ gap: 8, padding: "6px 14px", fontSize: "13px" }}
            >
              <Github size={14} />
              <span>Continue with GitHub</span>
            </button>
            {user && <button className="link-button" onClick={handleLogout} disabled={busy}>Leave guest session</button>}
            </>
          )}
        </div>
      </div>
    </aside>
  );
}
