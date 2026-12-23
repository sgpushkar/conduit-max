import { Clock } from "lucide-react";
import { Run } from "../lib/api";
import { outcome, OutcomeIcon, shortRepo } from "./PastRuns";

interface RunHistoryPanelProps {
  runs: Run[];
  activeRunId?: string;
  onSelectRun: (run: Run) => void;
}

export default function RunHistoryPanel({ runs, activeRunId, onSelectRun }: RunHistoryPanelProps) {
  if (runs.length === 0) return null;

  return (
    <section aria-label="Recent Runs" className="run-history">
      <h2 className="run-history-title">
        <Clock size={12} />
        Recent Remediation Runs ({runs.length})
      </h2>

      <div className="run-history-list">
        {runs.slice(0, 8).map((r) => (
          <button
            key={r.id}
            type="button"
            className="run-history-item"
            aria-current={r.id === activeRunId}
            title={shortRepo(r.repo_url)}
            onClick={() => onSelectRun(r)}
          >
            <OutcomeIcon run={r} />
            <span className="run-history-repo">{shortRepo(r.repo_url)}</span>
            <span className="run-history-state">{outcome(r).label}</span>
          </button>
        ))}
      </div>
    </section>
  );
}
