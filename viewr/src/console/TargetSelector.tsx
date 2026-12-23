import React, { useEffect } from "react";

export type TargetStatus = "active" | "pending_setup" | "offline" | "revoked";

export interface DeploymentTarget {
  target_id: string;
  label: string;
  mode: "read_only";
  status: TargetStatus;
  allowed_domains: string[];
  allowed_ports: number[];
  allowed_config_paths: string[];
  last_heartbeat_at: string | null;
  policy_revision: number;
  token_generation: number;
  gaps?: string[];
  installed?: string | null;
}

export interface RunLaunchPayload {
  repo_url: string;
  ref: string | null;
  auto_pr: false;
  target_id?: string;
}

export function isTargetSelectable(target: DeploymentTarget): boolean {
  return target.status === "active" && target.mode === "read_only";
}

export function buildRunLaunchPayload(options: {
  repoUrl: string;
  ref: string;
  selectedTargetId: string | null;
  targets: DeploymentTarget[];
  isGuest: boolean;
  isDemo: boolean;
}): { payload: RunLaunchPayload; warning?: string } {
  const base: RunLaunchPayload = {
    repo_url: options.repoUrl.trim(),
    ref: options.ref.trim() || null,
    // Migration policy: never enable auto_pr implicitly
    auto_pr: false,
  };

  // C1 rule: code-only run omits target_id completely
  if (!options.selectedTargetId) {
    return { payload: base };
  }

  // Guest and demo users may never attach a deployment target
  if (options.isGuest || options.isDemo) {
    return {
      payload: base,
      warning: "Guest and demo sessions cannot attach deployment targets. target_id omitted.",
    };
  }

  const target = options.targets.find((t) => t.target_id === options.selectedTargetId);
  if (!target || !isTargetSelectable(target)) {
    return {
      payload: base,
      warning: "Selected target is revoked, offline, or not enrolled. target_id omitted.",
    };
  }

  return {
    payload: {
      ...base,
      target_id: target.target_id,
    },
  };
}

export interface TargetSelectorProps {
  repoUrl: string;
  refName: string;
  targets: DeploymentTarget[];
  selectedTargetId: string | null;
  onSelectTarget: (targetId: string | null) => void;
  isGuest: boolean;
  isDemo: boolean;
  onOpenManager?: () => void;
  onLaunch?: (payload: RunLaunchPayload) => void;
}

export default function TargetSelector({
  repoUrl,
  refName,
  targets,
  selectedTargetId,
  onSelectTarget,
  isGuest,
  isDemo,
  onOpenManager,
  onLaunch,
}: TargetSelectorProps) {
  const blockedUser = isGuest || isDemo;
  const selectedTarget = selectedTargetId
    ? targets.find((t) => t.target_id === selectedTargetId) ?? null
    : null;
  const installedHere = repoUrl.trim().replace(/\/$/, "").replace(/\.git$/, "").toLowerCase() ===
    `https://github.com/${selectedTarget?.installed}`.toLowerCase();
  const selectionInvalidated = Boolean(
    selectedTargetId && (!selectedTarget || !isTargetSelectable(selectedTarget))
  );

  // Immediately clear pending selection if the target is revoked/inactive or user becomes guest/demo
  useEffect(() => {
    if (blockedUser && selectedTargetId !== null) {
      onSelectTarget(null);
      return;
    }
    if (selectionInvalidated) {
      onSelectTarget(null);
    }
  }, [blockedUser, selectedTargetId, selectionInvalidated, onSelectTarget]);

  const selectableTargets = targets.filter(isTargetSelectable);
  const { payload } = buildRunLaunchPayload({
    repoUrl,
    ref: refName,
    selectedTargetId: blockedUser ? null : selectedTargetId,
    targets,
    isGuest,
    isDemo,
  });

  return (
    <section aria-label="Run Target Selection" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      {blockedUser && (
        <div
          role="status"
          data-testid="target-blocked-banner"
          style={{ padding: 10, borderRadius: 12, background: "var(--amber-soft, rgba(245, 192, 74, 0.10))", border: "1px solid var(--amber-border, rgba(245, 192, 74, 0.30))", color: "var(--amber, #f5c04a)", fontSize: 12 }}
        >
          {isGuest ? "Guest" : "Demo"} sessions cannot enroll or select deployment targets. Runs are limited to code-only.
        </div>
      )}

      {selectionInvalidated && (
        <div
          role="alert"
          data-testid="target-revoked-banner"
          style={{ padding: 10, borderRadius: 12, background: "var(--crimson-soft, rgba(255, 107, 74, 0.10))", border: "1px solid var(--crimson-border, rgba(255, 107, 74, 0.30))", color: "var(--crimson, #ff6b4a)", fontSize: 12 }}
        >
          Previously selected target is no longer active. Selection was cleared to code-only.
        </div>
      )}

      <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
          <label htmlFor="target-selector-select" className="input-label">Server to check</label>
          {onOpenManager && !blockedUser && (
            <button type="button" className="link-button" onClick={onOpenManager}>Server details</button>
          )}
        </div>
        <select
          id="target-selector-select"
          name="target-selector"
          value={blockedUser || selectionInvalidated ? "" : selectedTargetId ?? ""}
          disabled={blockedUser}
          onChange={(e) => onSelectTarget(e.target.value || null)}
          className="select-input"
          style={{ paddingLeft: 14 }}
        >
          <option value="">None, check the code only</option>
          {selectableTargets.map((t) => (
            <option key={t.target_id} value={t.target_id}>
              {t.label}
            </option>
          ))}
        </select>
        {selectedTarget?.last_heartbeat_at && (
          <p style={{ margin: 0, fontSize: 12, color: "var(--fg-muted, #bfa3a1)" }}>
            Checked {new Date(selectedTarget.last_heartbeat_at).toLocaleString()}. Usable for 24 hours.
            {selectedTarget.gaps?.length
              ? ` Not available: ${selectedTarget.gaps.join(", ")}. Running the check with sudo usually fixes this.`
              : " Every check worked."}
          </p>
        )}
        {selectedTarget?.installed && (installedHere
          ? <p style={{ margin: 0, fontSize: 12, color: "var(--emerald, #4ade9b)" }}>This repository is installed on {selectedTarget.label}.</p>
          : <p role="status" style={{ margin: 0, fontSize: 12, color: "var(--amber, #f5c04a)" }}>
              {selectedTarget.label} has {selectedTarget.installed} installed, not the repository above. Its results will be about a different app.
            </p>)}
        {!blockedUser && !selectedTarget && (
          <p style={{ margin: 0, fontSize: 12, color: "var(--fg-muted, #bfa3a1)" }}>
            {selectableTargets.length
              ? "Choose a server to also check its open ports, firewall and proxy."
              : "To check a server too, save its check file in the server-checks folder, then reload this page."}
          </p>
        )}
        {!blockedUser && targets.filter((t) => t.status === "offline").map((t) => (
          <p key={t.target_id} role="status" style={{ margin: 0, fontSize: 12, color: "var(--amber, #f5c04a)" }}>
            {t.label}
          </p>
        ))}
      </div>

      {onLaunch && <div style={{ fontSize: 12, background: "var(--bg-input, #0f0708)", padding: 10, borderRadius: 12, border: "1px solid var(--border-subtle, #341416)" }}>
        <details>
        <summary style={{ color: "var(--fg-muted, #bfa3a1)", cursor: "pointer" }}>Request preview</summary>
        <pre data-testid="launch-payload-preview" style={{ margin: "6px 0 0", whiteSpace: "pre-wrap" }}>
          {JSON.stringify(payload, null, 2)}
        </pre>
        </details>
      </div>}

      {onLaunch && (
        <div>
          <button
            type="button"
            onClick={() => onLaunch(payload)}
            style={{
              padding: "8px 16px",
              borderRadius: 999,
              border: "none",
              background: "var(--button, #963238)",
              color: "var(--on-button, #fff4f1)",
              cursor: "pointer",
              fontWeight: 600,
              fontSize: 13,
            }}
          >
            Preview Launch Payload
          </button>
        </div>
      )}
    </section>
  );
}
