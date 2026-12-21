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
        background: "rgba(2, 6, 23, 0.8)",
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
          borderRadius: 12,
          border: "1px solid #334155",
          background: "#0f172a",
          color: "#e2e8f0",
          padding: 20,
          display: "flex",
          flexDirection: "column",
          gap: 16,
        }}
      >
        <header style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <div>
            <h2 style={{ margin: 0, fontSize: 18 }}>Authorized Deployment Targets</h2>
            <p style={{ margin: "4px 0 0", fontSize: 12, color: "#94a3b8" }}>
              {recordingsOnly ? "Only current, authorized recordings are listed. An operator manages enrollment and revocation." : "Owner enrollment only · Read-only mode"}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            style={{
              padding: "6px 12px",
              borderRadius: 6,
              border: "1px solid #475569",
              background: "#1e293b",
              color: "#f8fafc",
              cursor: "pointer",
              fontSize: 12,
            }}
          >
            Close
          </button>
        </header>

        {!isOwner && !recordingsOnly && (
          <div role="alert" style={{ padding: 10, borderRadius: 6, background: "#7f1d1d", color: "#fee2e2", fontSize: 12 }}>
            Only authenticated target owners can register, rotate, or revoke targets.
          </div>
        )}

        {ephemeralToken && (
          <div
            role="status"
            data-testid="ephemeral-setup-token"
            style={{ padding: 10, borderRadius: 6, background: "#1e3a8a", color: "#dbeafe", fontSize: 12 }}
          >
            <strong>
              {ephemeralToken.kind === "setup" ? "One-use setup token" : "Rotated token"} for{" "}
              <code>{ephemeralToken.targetId}</code> (cleared when modal closes):
            </strong>{" "}
            <code>{ephemeralToken.value}</code>
          </div>
        )}

        {!recordingsOnly && <form onSubmit={handleRegisterSubmit} style={{ border: "1px solid #334155", borderRadius: 8, padding: 12, display: "grid", gap: 10 }}>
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
                style={{ ...inputStyle, color: "#94a3b8" }}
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
            <div role="alert" style={{ fontSize: 12, color: "#fca5a5" }}>
              {formError}
            </div>
          )}
          <div>
            <button
              type="submit"
              disabled={!isOwner}
              style={{
                padding: "7px 14px",
                borderRadius: 6,
                border: "none",
                background: isOwner ? "#2563eb" : "#475569",
                color: "#f8fafc",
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
                border: "1px solid #334155",
                borderRadius: 8,
                padding: 10,
                background: "#020617",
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
                    padding: "2px 6px",
                    borderRadius: 999,
                    background:
                      t.status === "active"
                        ? "#065f46"
                        : t.status === "revoked"
                        ? "#7f1d1d"
                        : "#78350f",
                    color: "#f8fafc",
                  }}
                >
                  {t.status}
                </span>
                <div style={{ color: "#94a3b8", marginTop: 4 }}>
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
                    style={{ ...smallBtn, border: "1px solid #ef4444", background: "#7f1d1d" }}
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
  padding: "6px 8px",
  borderRadius: 4,
  border: "1px solid #475569",
  background: "#020617",
  color: "#f8fafc",
};

const smallBtn: React.CSSProperties = {
  padding: "5px 10px",
  borderRadius: 6,
  border: "1px solid #475569",
  background: "#1e293b",
  color: "#f8fafc",
  cursor: "pointer",
  fontSize: 11,
};
