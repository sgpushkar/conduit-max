import React, { useEffect, useState } from "react";
import { DeploymentTarget } from "./TargetSelector";

export interface TargetManagerModalProps {
  isOpen: boolean;
  onClose: () => void;
  targets: DeploymentTarget[];
  isOwner: boolean;
  recordingsOnly?: boolean;
  onRegister?: (input: {
    label: string;
    allowed_domains: string[];
    allowed_ports: number[];
    allowed_config_paths: string[];
  }) => { target: DeploymentTarget; oneUseSetupToken: string };
  onHeartbeat?: (targetId: string) => void;
  onRotateToken?: (targetId: string) => string;
  onRevoke?: (targetId: string) => void;
}

export default function TargetManagerModal({
  isOpen,
  onClose,
  targets,
  isOwner,
  recordingsOnly = false,
  onRegister,
  onHeartbeat,
  onRotateToken,
  onRevoke,
}: TargetManagerModalProps) {
  const [label, setLabel] = useState("");
  const [domains, setDomains] = useState("staging.example.internal");
  const [ports, setPorts] = useState("80, 443");
  const [paths, setPaths] = useState("/etc/nginx/sites-enabled");
  const [ephemeralToken, setEphemeralToken] = useState<{ targetId: string; value: string; kind: "setup" | "rotated" } | null>(null);
  const [formError, setFormError] = useState("");

  // Never retain ephemeral one-use tokens when the modal closes
  useEffect(() => {
    if (!isOpen) {
      setEphemeralToken(null);
      setFormError("");
    }
  }, [isOpen]);

  useEffect(() => {
    if (!isOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  const handleRegisterSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!isOwner || recordingsOnly || !onRegister) return;
    if (!label.trim()) {
      setFormError("Target label is required.");
      return;
    }
    const parsedPorts = ports
      .split(",")
      .map((p) => Number(p.trim()))
      .filter((n) => Number.isInteger(n) && n > 0 && n <= 65535);
    const parsedDomains = domains
      .split(",")
      .map((d) => d.trim())
      .filter(Boolean);
    const parsedPaths = paths
      .split(",")
      .map((p) => p.trim())
      .filter(Boolean);

    setFormError("");
    const result = onRegister({
      label: label.trim(),
      allowed_domains: parsedDomains,
      allowed_ports: parsedPorts,
      allowed_config_paths: parsedPaths,
    });
    setEphemeralToken({
      targetId: result.target.target_id,
      value: result.oneUseSetupToken,
      kind: "setup",
    });
    setLabel("");
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Manage Authorized Deployment Targets"
      style={{
        position: "fixed",
        inset: 0,
        background: "rgba(10, 6, 6, 0.82)",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        padding: 16,
        zIndex: 50,
      }}
    >
      <div
        style={{
          width: "100%",
          maxWidth: 720,
          maxHeight: "90vh",
          overflowY: "auto",
          borderRadius: 18,
          border: "1px solid var(--border-subtle, #341416)",
          background: "var(--bg-card, #170a0b)",
          color: "var(--fg-main, #f5e9e6)",
          padding: 20,
          display: "flex",
          flexDirection: "column",
          gap: 16,
        }}
      >
        <header style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <div>
            <h2 style={{ margin: 0, fontSize: 18 }}>Authorized Deployment Targets</h2>
            <p style={{ margin: "4px 0 0", fontSize: 12, color: "var(--fg-muted, #bfa3a1)" }}>
              {recordingsOnly ? "Only current, authorized recordings are listed. An operator manages enrollment and revocation." : "Owner enrollment only · Read-only mode"}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            style={{
              padding: "6px 14px",
              borderRadius: 999,
              border: "1px solid var(--border-subtle, #341416)",
              background: "var(--bg-card-hover, #1e0c0d)",
              color: "var(--fg-main, #f5e9e6)",
              cursor: "pointer",
              fontSize: 12,
            }}
          >
            Close
          </button>
        </header>

        {!isOwner && !recordingsOnly && (
          <div role="alert" style={{ padding: 10, borderRadius: 12, background: "var(--crimson-soft, rgba(255, 107, 74, 0.10))", border: "1px solid var(--crimson-border, rgba(255, 107, 74, 0.30))", color: "var(--crimson, #ff6b4a)", fontSize: 12 }}>
            Only authenticated target owners can register, rotate, or revoke targets.
          </div>
        )}

        {ephemeralToken && (
          <div
            role="status"
            data-testid="ephemeral-setup-token"
            style={{ padding: 10, borderRadius: 12, background: "var(--accent-soft, rgba(232, 180, 160, 0.10))", border: "1px solid var(--accent-border, #712428)", color: "var(--accent, #e8b4a0)", fontSize: 12 }}
          >
            <strong>
              {ephemeralToken.kind === "setup" ? "One-use setup token" : "Rotated token"} for{" "}
              <code>{ephemeralToken.targetId}</code> (cleared when modal closes):
            </strong>{" "}
            <code>{ephemeralToken.value}</code>
          </div>
        )}

        {!recordingsOnly && <form onSubmit={handleRegisterSubmit} style={{ border: "1px solid var(--border-subtle, #341416)", borderRadius: 12, padding: 12, display: "grid", gap: 10 }}>
          <h3 style={{ margin: 0, fontSize: 14 }}>Register New Target (read_only)</h3>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
            <label htmlFor="target-reg-label" style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
              Target Label
              <input
                id="target-reg-label"
                name="target-label"
                type="text"
                value={label}
                disabled={!isOwner}
                onChange={(e) => setLabel(e.target.value)}
                placeholder="e.g. prod-readonly-01"
                style={inputStyle}
              />
            </label>
            <label htmlFor="target-reg-mode" style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
              Mode (Locked)
              <input
                id="target-reg-mode"
                name="target-mode"
                type="text"
                value="read_only"
                readOnly
                disabled
                style={{ ...inputStyle, color: "var(--fg-muted, #bfa3a1)" }}
              />
            </label>
            <label htmlFor="target-reg-domains" style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
              Allowed Domains (comma-separated)
              <input
                id="target-reg-domains"
                name="target-domains"
                type="text"
                value={domains}
                disabled={!isOwner}
                onChange={(e) => setDomains(e.target.value)}
                style={inputStyle}
              />
            </label>
            <label htmlFor="target-reg-ports" style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
              Allowed Ports (comma-separated)
              <input
                id="target-reg-ports"
                name="target-ports"
                type="text"
                value={ports}
                disabled={!isOwner}
                onChange={(e) => setPorts(e.target.value)}
                style={inputStyle}
              />
            </label>
          </div>
          <label htmlFor="target-reg-paths" style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
            Allowed Config Paths (comma-separated)
            <input
              id="target-reg-paths"
              name="target-paths"
              type="text"
              value={paths}
              disabled={!isOwner}
              onChange={(e) => setPaths(e.target.value)}
              style={inputStyle}
            />
          </label>
          {formError && (
            <div role="alert" style={{ fontSize: 12, color: "var(--crimson, #ff6b4a)" }}>
              {formError}
            </div>
          )}
          <div>
            <button
              type="submit"
              disabled={!isOwner}
              style={{
                padding: "7px 16px",
                borderRadius: 999,
                border: "none",
                background: isOwner ? "var(--button, #963238)" : "var(--bg-card-active, #2d1012)",
                color: isOwner ? "var(--on-button, #fff4f1)" : "var(--fg-dim, #957775)",
                cursor: isOwner ? "pointer" : "not-allowed",
                fontWeight: 600,
                fontSize: 12,
              }}
            >
              Register &amp; Generate One-Use Setup Token
            </button>
          </div>
        </form>}

        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          <h3 style={{ margin: 0, fontSize: 14 }}>{recordingsOnly ? "Authorized recordings" : "Enrolled Targets"} ({targets.length})</h3>
          {targets.map((t) => (
            <article
              key={t.target_id}
              data-testid={`target-row-${t.target_id}`}
              style={{
                border: "1px solid var(--border-subtle, #341416)",
                borderRadius: 12,
                padding: 10,
                background: "var(--bg-input, #0f0708)",
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                gap: 12,
                flexWrap: "wrap",
              }}
            >
              <div style={{ fontSize: 12 }}>
                <strong>{t.label}</strong> (<code>{t.target_id}</code>) ·{" "}
                <span
                  data-testid={`target-status-${t.target_id}`}
                  style={{
                    padding: "2px 8px",
                    borderRadius: 999,
                    background:
                      t.status === "active"
                        ? "var(--emerald-soft, rgba(74, 222, 155, 0.10))"
                        : t.status === "revoked"
                        ? "var(--crimson-soft, rgba(255, 107, 74, 0.10))"
                        : "var(--amber-soft, rgba(245, 192, 74, 0.10))",
                    color:
                      t.status === "active"
                        ? "var(--emerald, #4ade9b)"
                        : t.status === "revoked"
                        ? "var(--crimson, #ff6b4a)"
                        : "var(--amber, #f5c04a)",
                  }}
                >
                  {t.status}
                </span>
                <div style={{ color: "var(--fg-muted, #bfa3a1)", marginTop: 4 }}>
                  {recordingsOnly ? <>
                    Read only · Revision {t.policy_revision} · {t.allowed_domains.join(", ")}
                  </> : <>
                    mode: <code>{t.mode}</code> · token gen: <code>{t.token_generation}</code> · heartbeat:{" "}
                    <code>{t.last_heartbeat_at ?? "none"}</code>
                  </>}
                </div>
              </div>
              {!recordingsOnly && isOwner && onHeartbeat && onRotateToken && onRevoke && t.status !== "revoked" && (
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  <button
                    type="button"
                    onClick={() => onHeartbeat(t.target_id)}
                    style={smallBtn}
                  >
                    Heartbeat
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      const next = onRotateToken(t.target_id);
                      setEphemeralToken({ targetId: t.target_id, value: next, kind: "rotated" });
                    }}
                    style={smallBtn}
                  >
                    Rotate Token
                  </button>
                  <button
                    type="button"
                    onClick={() => onRevoke(t.target_id)}
                    style={{
                      ...smallBtn,
                      border: "1px solid var(--crimson-border, rgba(255, 107, 74, 0.30))",
                      background: "var(--crimson-soft, rgba(255, 107, 74, 0.10))",
                      color: "var(--crimson, #ff6b4a)",
                    }}
                  >
                    Revoke
                  </button>
                </div>
              )}
            </article>
          ))}
        </div>
      </div>
    </div>
  );
}

const inputStyle: React.CSSProperties = {
  padding: "6px 10px",
  borderRadius: 12,
  border: "1px solid var(--border-subtle, #341416)",
  background: "var(--bg-input, #0f0708)",
  color: "var(--fg-main, #f5e9e6)",
};

const smallBtn: React.CSSProperties = {
  padding: "5px 12px",
  borderRadius: 999,
  border: "1px solid var(--border-subtle, #341416)",
  background: "var(--bg-card-hover, #1e0c0d)",
  color: "var(--fg-main, #f5e9e6)",
  cursor: "pointer",
  fontSize: 12,
};
