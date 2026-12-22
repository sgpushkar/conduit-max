import { Clock, ShieldCheck, ShieldAlert, XCircle, GitPullRequest } from "lucide-react";
import { Run } from "../lib/api";

interface RunHistoryPanelProps {
  runs: Run[];
  activeRunId?: string;
  onSelectRun: (run: Run) => void;
}

export default function RunHistoryPanel({ runs, activeRunId, onSelectRun }: RunHistoryPanelProps) {
  if (runs.length === 0) return null;

  const shortRepo = (url: string) => url.replace(/^https?:\/\/github\.com\//, "");

  return (
    <section
      aria-label="Recent Runs"
      style={{
        width: "100%",
        background: "var(--bg-card)",
        border: "1px solid var(--border-subtle)",
        borderRadius: 18,
        padding: "12px 16px",
        display: "flex",
        flexDirection: "column",
        gap: 8,
      }}
    >
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", fontSize: "12px", color: "var(--fg-dim)" }}>
        <span style={{ display: "inline-flex", alignItems: "center", gap: 6, fontWeight: 500, color: "var(--fg-muted)" }}>
          <Clock size={12} />
          Recent Remediation Runs ({runs.length})
        </span>
      </div>

      <div style={{ display: "flex", gap: 6, overflowX: "auto", paddingBottom: 2 }}>
        {runs.map((r) => {
          const isActive = r.id === activeRunId;
          return (
            <button
              key={r.id}
              type="button"
              onClick={() => onSelectRun(r)}
              style={{
                flexShrink: 0,
                display: "flex",
                alignItems: "center",
                gap: 7,
                padding: "5px 12px",
                borderRadius: 999,
                border: `1px solid ${isActive ? "var(--border-hover)" : "var(--border-subtle)"}`,
                background: isActive ? "var(--bg-card-active)" : "transparent",
                color: "var(--fg-main)",
                fontSize: "12px",
                cursor: "pointer",
              }}
            >
              {r.pr_url ? (
                <GitPullRequest size={13} color="var(--emerald)" />
              ) : r.verified ? (
                <ShieldCheck size={13} color="var(--emerald)" />
              ) : r.state === "failed" || r.state === "rejected" ? (
                <XCircle size={13} color="var(--crimson)" />
              ) : (
                <ShieldAlert size={13} color="var(--amber)" />
              )}
              <span style={{ fontWeight: 600 }}>{shortRepo(r.repo_url)}</span>
              <span style={{ fontFamily: "var(--font-mono)", fontSize: "10px", color: "var(--fg-dim)" }}>
                {r.state}
              </span>
            </button>
          );
        })}
      </div>
    </section>
  );
}
