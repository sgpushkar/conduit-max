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
    <section aria-label="Recent Runs" className="run-history">
      <h2 className="run-history-title">
        <Clock size={12} />
        Recent Remediation Runs ({runs.length})
      </h2>

      <div className="run-history-list">
        {runs.map((r) => (
          <button
            key={r.id}
            type="button"
            className="run-history-item"
            aria-current={r.id === activeRunId}
            title={shortRepo(r.repo_url)}
            onClick={() => onSelectRun(r)}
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
            <span className="run-history-repo">{shortRepo(r.repo_url)}</span>
            <span className="run-history-state">{r.state}</span>
          </button>
        ))}
      </div>
    </section>
  );
}
