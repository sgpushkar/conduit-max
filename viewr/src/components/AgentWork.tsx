import { useEffect, useState } from "react";
import { Check, Finding, needsManualCheck, Run, TERMINAL } from "../lib/api";

type Evidence =
  | { kind: "findings"; label: string; items: { where: string; severity: string; message: string }[] }
  | { kind: "diff"; label: string; diff: string }
  | { kind: "text"; label: string; text: string }
  | { kind: "checks"; label: string; checks: Check[] };

export interface Step {
  key: string;
  agent: string;
  /** stopped: the run ended while this agent was working. */
  status: "waiting" | "running" | "done" | "problem" | "stopped" | "skipped";
  title: string;
  evidence?: Evidence;
  startedAt?: string;
  endedAt?: string;
}

const count = (n: number, thing: string) => `${n} ${thing}${n === 1 ? "" : "s"}`;
const listed = (findings: Finding[]) =>
  findings.map(f => ({ where: `${f.file}:${f.line}`, severity: f.severity, message: f.message }));

/** What every agent did, is doing or will do, taken only from what the run recorded. */
export function agentWork(run: Run): Step[] {
  const ended = TERMINAL.includes(run.state) || run.state === "awaiting_approval";
  const working = run.history.filter(h => !TERMINAL.includes(h.state) && h.state !== "awaiting_approval");
  const at = working[working.length - 1]?.state ?? run.state; // the last state in which an agent worked
  const now = ended ? "stopped" : "running";
  const steps: Step[] = [];
  const timing = (index: number) => ({ startedAt: run.history[index]?.at, endedAt: run.history[index + 1]?.at });
  const later = (key: string, agent: string, title: string) => { if (!ended) steps.push({ key, agent, status: "waiting", title }); };

  const reading = !run.scan && (run.inventory?.status ?? "pending") === "pending";
  const scanTime = { startedAt: run.history.find(h => h.state === (at === "cloning" ? "cloning" : "scanning"))?.at };
  if (!reading) {
    const { status, languages, manifest_count: manifests } = run.inventory ?? {};
    const known = status !== "unavailable" && status !== "failed";
    steps.push({ key: "analyzer", agent: "Repo Analyzer", status: known ? "done" : "problem",
      title: !known ? "Could not read the project's layout"
        : `Read the project${languages?.length ? `: ${languages.join(", ")}` : ""}${manifests ? `, ${count(manifests, "dependency file")}` : ""}` });
  } else if (at === "cloning" || at === "scanning") {
    steps.push({ key: "analyzer", agent: "Repo Analyzer", status: now, ...scanTime,
      title: at === "cloning" ? "Copying the repository" : "Reading the project's languages and files" });
  } else later("analyzer", "Repo Analyzer", "Will read the project's languages and files");

  if (run.scan) {
    const found = run.scan.findings;
    steps.push({ key: "scanner", agent: "Scanner", status: run.scan.status === "ok" ? "done" : "problem",
      title: run.scan.status !== "ok" ? run.scan.note || "The scan did not finish"
        : (found.length ? `Found ${count(found.length, "problem")}` : run.scan.note ? "Found no problems in what it read" : "Found no problems")
          + (run.scan.note ? `. ${run.scan.note}` : ""),
      evidence: found.length ? { kind: "findings", label: "What it found", items: listed(found) } : undefined });
  } else if (!reading && at === "scanning") {
    steps.push({ key: "scanner", agent: "Scanner", status: now, title: "Searching the code for security problems", ...scanTime });
  } else later("scanner", "Scanner", "Will search the code for security problems");

  if (!run.target_id) {
    steps.push({ key: "server", agent: "Server agents", status: "skipped", title: "Not needed: no server was chosen for this run" });
  } else if (run.infrastructure) {
    const { coverage = [], findings = [] } = run.infrastructure;
    const analyzing = !run.infrastructure.findings && at === "scanning";
    const read = coverage.filter(c => c.status === "completed").length;
    steps.push({ key: "inspector", agent: "Inspector", status: read === coverage.length ? "done" : "problem",
      title: `Read ${read} of ${count(coverage.length, "area")} in the server's recorded facts` });
    if (analyzing) steps.push({ key: "infra", agent: "Infra Analyzer", status: now, title: "Looking for problems on the server" });
    else steps.push({ key: "infra", agent: "Infra Analyzer", status: "done",
      title: findings.length ? `Reported ${count(findings.length, "server finding")}` : "Nothing to report on the server",
      evidence: findings.length ? { kind: "findings", label: "What it found",
        items: findings.map(f => ({ where: run.target_id!, severity: f.severity,
          message: f.impact ? `${f.title}. ${f.impact}` : f.title })) } : undefined });
  } else {
    if (run.scan?.status === "ok" && at === "scanning")
      steps.push({ key: "inspector", agent: "Inspector", status: now, title: "Reading the server's recorded facts" });
    else later("inspector", "Inspector", "Will read the server's recorded facts");
    later("infra", "Infra Analyzer", "Will look for problems on the server");
  }

  const records = run.patch_history ?? [];
  const attempts = Math.max(run.attempts, ...records.map(r => r.attempt));
  const starts = run.history.flatMap((h, i) => h.state === "patching" ? [i] : []);
  let why: Evidence | undefined; // what sent the work back to the Coder
  for (let n = 1; n <= attempts; n++) {
    const record = records.find(r => r.attempt === n);
    // Until an attempt is recorded, run.review and run.tests may still describe the one before it.
    const open = !record && n === run.attempts;
    const name = (agent: string) => attempts > 1 ? `${agent}, attempt ${n}` : agent;
    const start = starts[n - 1] ?? -1;
    const timed = (offset: number) => start < 0 ? {} : timing(start + offset);

    if (open && at === "patching") {
      const left = n > 1 && run.tests?.remaining_findings?.length ? run.tests.remaining_findings : run.scan?.findings ?? [];
      steps.push({ key: `coder-${n}`, agent: name("Coder"), status: now, ...timed(0),
        title: n > 1 ? "Writing a new fix, using what went wrong" : `Writing a fix for ${count(left.length, "problem")}`,
        evidence: why ?? { kind: "findings", label: "What it is fixing", items: listed(left) } });
      later("reviewer-next", "Reviewer", "Will look for a reason to reject the patch");
      later("tester-next", "Tester", "Will run the tests and scan again");
      break;
    }
    const diff = record ? record.diff : run.patch?.diff ?? "";
    if (!diff) {
      const text = record?.explanation || run.patch?.note || "";
      steps.push({ key: `coder-${n}`, agent: name("Coder"), status: "problem", ...timed(0),
        title: needsManualCheck(run) ? "Left these for you to check by hand" : "Its patch could not be used",
        evidence: text ? { kind: "text", label: needsManualCheck(run) ? "Why" : "What went wrong", text } : undefined });
      why = text ? { kind: "text", label: "Why it is trying again", text } : undefined;
      continue;
    }
    const files = record?.files ?? run.files;
    const patch: Evidence = { kind: "diff", label: "The patch it wrote", diff };
    steps.push({ key: `coder-${n}`, agent: name("Coder"), status: "done", title: `Changed ${files.join(", ") || "the code"}`,
      evidence: patch, ...timed(0) });

    if (open && at === "reviewing") {
      steps.push({ key: `reviewer-${n}`, agent: name("Reviewer"), status: now, title: "Reading the patch, looking for a reason to reject it",
        evidence: { ...patch, label: "What it is reading" }, ...timed(1) });
      later("tester-next", "Tester", "Will run the tests and scan again");
      break;
    }
    const verdict = record ? record.review_verdict : run.review?.verdict;
    const summary = (record ? record.review_summary : run.review?.summary) ?? "";
    const review: Evidence | undefined = summary ? { kind: "text", label: "What it said", text: summary } : undefined;
    steps.push({ key: `reviewer-${n}`, agent: name("Reviewer"), status: verdict === "approved" ? "done" : "problem", evidence: review, ...timed(1),
      title: verdict === "approved" ? "Approved the patch" : verdict === "changes_requested" ? "Asked for changes, so it goes back to the Coder"
        : verdict === "rejected" ? "Rejected the patch" : "Could not finish the review" });
    why = review && { ...review, label: "Why it is trying again" };
    if (verdict !== "approved") continue;

    if (open && at === "testing") {
      steps.push({ key: `tester-${n}`, agent: name("Tester"), status: now, title: "Running the tests with no network, then scanning the patched code", ...timed(2) });
      break;
    }
    const passed = record?.tests_passed === true;
    // Only the newest test report is kept on the run.
    const tested = records.filter(r => r.tests_passed != null);
    const owner = ended && run.partial ? run.attempts : tested[tested.length - 1]?.attempt;
    const report = owner === n ? run.tests : null;
    const checks = report?.checks ?? [];
    const ok = checks.filter(c => c.status === "passed").length;
    const left = report?.remaining_findings ?? [];
    steps.push({ key: `tester-${n}`, agent: name("Tester"), status: passed ? "done" : "problem", ...timed(2),
      title: (checks.length ? `${ok} of ${checks.length} checks passed` : passed ? "All checks passed" : "The checks did not all pass")
        + (left.length ? `, ${count(left.length, "problem")} left` : "")
        + (!passed && n < attempts ? ", so it goes back to the Coder" : ""),
      evidence: checks.length ? { kind: "checks", label: "The checks", checks } : undefined });
    const broken = checks.filter(c => c.status !== "passed");
    why = left.length ? { kind: "findings", label: "Problems still there", items: listed(left) }
      : broken.length ? { kind: "checks", label: "Why it is trying again", checks: broken } : undefined;
  }
  if (!attempts) {
    later("coder", "Coder", "Will write a fix");
    later("reviewer-next", "Reviewer", "Will look for a reason to reject the patch");
    later("tester-next", "Tester", "Will run the tests and scan again");
  }

  if (ended) {
    const note = run.error || run.history[run.history.length - 1]?.note || "";
    const good = run.verified;
    steps.push({ key: "result", agent: "Result", status: good ? "done" : run.state === "completed" && !run.scan?.findings.length ? "done" : "problem",
      title: run.state === "awaiting_approval" ? (good ? "Verified. Waiting for your decision" : "Partly fixed, not verified. Waiting for your decision")
        : run.state === "cancelled" ? "You cancelled this run" : note || `Run ${run.state}` });
  }
  return steps;
}

function Seconds({ step }: { step: Step }) {
  const live = step.status === "running";
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    if (!live) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [live]);
  if (!step.startedAt || (!live && !step.endedAt)) return null;
  const seconds = Math.max(0, Math.round(((live ? now : Date.parse(step.endedAt!)) - Date.parse(step.startedAt)) / 1000));
  return <time>{seconds < 60 ? `${seconds}s` : `${Math.floor(seconds / 60)}m ${seconds % 60}s`}</time>;
}

function EvidenceView({ evidence }: { evidence: Evidence }) {
  if (evidence.kind === "diff") return (
    <pre tabIndex={0} aria-label={evidence.label}><code>{evidence.diff.split("\n").filter(l => !/^(diff --git|index |--- |\+\+\+ )/.test(l)).map((line, i) =>
      <span key={i} className={line[0] === "+" ? "added" : line[0] === "-" ? "removed" : undefined}>{line || " "}</span>)}</code></pre>
  );
  if (evidence.kind === "text") return <p>{evidence.text}</p>;
  if (evidence.kind === "checks") return (
    <ul>{evidence.checks.map((check, i) => (
      <li key={i}><b className={check.status}>{check.status}</b> {check.name}
        {check.status !== "passed" && check.output && <pre tabIndex={0} aria-label={`${check.name} output`}>{check.output.slice(-600)}</pre>}</li>
    ))}</ul>
  );
  return (
    <ul>{evidence.items.slice(0, 5).map((item, i) => (
      <li key={i}><b className={item.severity}>{item.severity}</b> <code>{item.where}</code> {item.message}</li>
    ))}{evidence.items.length > 5 && <li>and {evidence.items.length - 5} more</li>}</ul>
  );
}

/** The same work as the 3D view, as a list. */
export default function AgentWork({ steps }: { steps: Step[] }) {
  const current = steps.find(s => s.status === "running");
  const finished = steps.filter(s => s.evidence && s.status !== "running");
  // One piece of evidence open at a time, so the working agent stays in view.
  const shown = current?.evidence ? current : finished[finished.length - 1];
  return (
    <section className="work" aria-label="Agents at work">
      <p className="sr-only" role="status">{current ? `${current.agent}: ${current.title}` : steps[steps.length - 1]?.title}</p>
      <ol>
        {steps.map(step => (
          <li key={step.key} className={step.status} data-testid={`work-${step.key}`} aria-current={step === current ? "step" : undefined}>
            <div className="work-line">
              <h3>{step.agent}</h3>
              <p>{step.title}</p>
              <Seconds step={step} />
            </div>
            {step.evidence && (
              <details open={step === shown}>
                <summary>{step.evidence.label}</summary>
                <div className="work-evidence"><EvidenceView evidence={step.evidence} /></div>
              </details>
            )}
          </li>
        ))}
      </ol>
    </section>
  );
}
