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
