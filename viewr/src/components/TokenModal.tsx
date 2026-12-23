import { useState } from "react";
import { X, Github, LogOut, CheckCircle2 } from "lucide-react";
import { logout, Me } from "../lib/api";
import SignInOptions from "./SignInOptions";

interface TokenModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSuccess: () => void;
  oauthConfigured: boolean;
  user?: Me | null | undefined;
}

export default function TokenModal({
  isOpen,
  onClose,
  onSuccess,
  oauthConfigured,
  user,
}: TokenModalProps) {
  const [busy, setBusy] = useState(false);

  if (!isOpen) return null;

  const handleLogout = async () => {
    setBusy(true);
    try {
      await logout();
      onSuccess();
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="modal-overlay" onClick={onClose} id="modal-auth-overlay">
      <div
        className="modal-card"
        onClick={(e) => e.stopPropagation()}
        id="modal-auth-card"
        style={{ maxWidth: 480 }}
      >
        {/* Header */}
        <div className="modal-header">
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <div
              style={{
                width: 34,
                height: 34,
                borderRadius: 12,
                background: "var(--accent-soft)",
                border: "1px solid var(--accent-border)",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                color: "var(--accent)",
              }}
            >
              <Github size={18} />
            </div>
            <div>
              <h3 className="modal-title" style={{ fontSize: "16px", fontWeight: 700 }}>
                GitHub Authentication
              </h3>
              <p style={{ fontSize: "12px", color: "var(--fg-muted)" }}>
                Sign in to scan private repositories and create remediation PRs
              </p>
            </div>
          </div>
          <button className="modal-close" onClick={onClose} id="btn-close-modal">
            <X size={16} />
          </button>
        </div>

        {/* If user is already authenticated */}
        {user?.has_token ? (
          <div
            style={{
              background: "var(--emerald-soft)",
              border: "1px solid var(--emerald-border)",
              borderRadius: 12,
              padding: 16,
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: 12,
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
              {user.avatar_url ? (
                <img
                  src={user.avatar_url}
                  alt={user.login}
                  style={{ width: 36, height: 36, borderRadius: "50%", objectFit: "cover" }}
                />
              ) : (
                <div
                  style={{
                    width: 36,
                    height: 36,
                    borderRadius: "50%",
                    background: "var(--emerald-soft)",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                    color: "var(--emerald)",
                  }}
                >
                  <CheckCircle2 size={18} />
                </div>
              )}
              <div>
                <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                  <span style={{ fontSize: "14px", fontWeight: 600, color: "var(--fg-main)" }}>
                    {user.login}
                  </span>
                  <span
                    style={{
                      fontSize: "12px",
                      fontWeight: 600,
                      color: "var(--emerald)",
                      background: "var(--emerald-soft)",
                      padding: "1px 6px",
                      borderRadius: 4,
                    }}
                  >
                    Connected
                  </span>
                </div>
                <p style={{ fontSize: "12px", color: "var(--fg-muted)", marginTop: 2 }}>
                  Authenticated with full repository access
                </p>
              </div>
            </div>
            <button
              type="button"
              className="btn-danger"
              onClick={handleLogout}
              disabled={busy}
              style={{ fontSize: "12px", padding: "6px 12px", gap: 5 }}
            >
              <LogOut size={12} />
              <span>Sign Out</span>
            </button>
          </div>
        ) : (
          <SignInOptions oauthConfigured={oauthConfigured} onSuccess={() => { onSuccess(); onClose(); }} />
        )}
      </div>
    </div>
  );
}
