import { GitPullRequest, ShieldAlert, ShieldCheck, XCircle } from "lucide-react";
import { needsManualCheck, Run, TERMINAL } from "../lib/api";

type Tone = "good" | "warn" | "bad";

export function outcome(run: Run): { label: string; tone: Tone } {
  if (run.pr_url) return { label: "PR opened", tone: "good" };
  if (run.state === "failed") return { label: "Failed", tone: "bad" };
  if (run.state === "rejected") return { label: "Discarded", tone: "bad" };
  if (run.state === "cancelled") return { label: "Cancelled", tone: "warn" };
  if (run.verified) return { label: "Verified", tone: "good" };
  if (run.partial) return { label: "Partly fixed", tone: "warn" };
  if (run.state === "completed" && run.scan?.note && !run.scan.findings.length) return { label: "Partly scanned", tone: "warn" };
  if (needsManualCheck(run)) return { label: "Check by hand", tone: "warn" };
  if (run.state === "completed") return run.scan?.findings.length ? { label: "No fix made", tone: "warn" } : { label: "No problems", tone: "good" };
  return { label: TERMINAL.includes(run.state) ? run.state : "Running", tone: "warn" };
}

export function OutcomeIcon({ run, size = 13 }: { run: Run; size?: number }) {
  const { tone } = outcome(run);
  if (run.pr_url) return <GitPullRequest size={size} color="var(--emerald)" />;
  if (tone === "good") return <ShieldCheck size={size} color="var(--emerald)" />;
  if (tone === "bad") return <XCircle size={size} color="var(--crimson)" />;
  return <ShieldAlert size={size} color="var(--amber)" />;
}

export const shortRepo = (url: string) => url.replace(/^https?:\/\/github\.com\//, "");
const count = (n: number, one: string, many = one + "s") => `${n} ${n === 1 ? one : many}`;

/** Everything the signed-in user has run, good and bad. The numbers come only from these runs. */
export default function PastRuns({ runs, onSelectRun }: { runs: Run[]; onSelectRun: (run: Run) => void }) {
  const found = runs.reduce((sum, r) => sum + (r.scan?.findings.length ?? 0), 0);
  return (
    <section className="past-runs" aria-label="Your past work">
      <header>
        <h2>Your past work</h2>
        <p>{runs.length === 0 ? "Your scans will be listed here, including the ones that fail." : [
          count(runs.length, "scan"),
          count(found, "problem") + " found",
          count(runs.filter(r => r.verified).length, "verified fix", "verified fixes"),
          count(runs.filter(r => r.pr_url).length, "pull request"),
          count(runs.filter(r => r.state === "failed").length, "failed scan"),
        ].join(", ")}</p>
      </header>
      <ul>
        {runs.map(run => {
          const { label, tone } = outcome(run);
          const facts = [
            run.scan && count(run.scan.findings.length, "problem") + " found",
            run.files.length > 0 && count(run.files.length, "file") + " changed",
            run.attempts > 0 && count(run.attempts, "attempt"),
            run.target_id && `server ${run.target_id}`,
          ].filter(Boolean).join(", ");
          return <li key={run.id}>
            <button type="button" onClick={() => onSelectRun(run)}>
              <OutcomeIcon run={run} size={16} />
              <span className="past-run-main">
                <b>{shortRepo(run.repo_url)}</b>
                <span>{run.state === "failed" && run.error ? run.error : facts}</span>
              </span>
              <span className={`past-run-result ${tone}`}>{label}</span>
              {run.created_at && <time dateTime={run.created_at}>
                {new Date(run.created_at).toLocaleString(undefined, { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })}
              </time>}
            </button>
          </li>;
        })}
      </ul>
    </section>
  );
}
