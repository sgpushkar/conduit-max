import { useState } from "react";
import EvidencePanel from "../../../sukant/console/EvidencePanel";
import InspectionFeed from "../../../sukant/console/InspectionFeed";
import VerificationTable from "../../../sukant/console/VerificationTable";
import ReportsDrawer from "../../../sukant/console/ReportsDrawer";
import type { ReportBundle } from "../../../sukant/console/contracts";
import { me, reportBundle, Run } from "../lib/api";

function version({generated_at, ...data}: ReportBundle) {
  return JSON.stringify(data);
}

export default function RunReports({ run, owner }: { run: Run; owner: string }) {
  const [bundle, setBundle] = useState<ReportBundle | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  type Tab = "Evidence" | "Inspection" | "Verification" | "View security reports";
  const [tab, setTab] = useState<Tab | null>(null);
  async function load(next: Tab) {
    setTab(null);
    setBundle(null);
    setBusy(true);
    setError("");
    try {
      const report = await reportBundle(run.id);
      if (report.run_id !== run.id || report.schema_version !== "1.0.0" || (await me()).user_id !== owner)
        throw new Error("Report or session changed. Refresh the run.");
      setBundle(report);
      setTab(next);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Report unavailable");
    } finally {
      setBusy(false);
    }
  }
  async function authorizeExport() {
    if (!bundle) return false;
    const current = await reportBundle(run.id);
    return (await me()).user_id === owner && version(current) === version(bundle);
  }
  const findings = bundle ? [...bundle.application_security.findings, ...bundle.infrastructure_security.findings] : [];
  const remediation = bundle?.remediation;
  const observations = bundle?.infrastructure_security.extra?.observations ??
    (bundle?.infrastructure_security.findings ?? []).filter(f => f.evidence_refs.length).map(f => ({
      id: f.id, target_id: bundle?.scope.target_id ?? "", domain: f.category,
      summary: f.title, evidence_refs: f.evidence_refs, facts: {},
      limitations: ["Finding summary from recorded evidence. Raw host facts are withheld."],
    }));
  return <section aria-label="Run reports" className="console-stack">
    <div className="console-switch">
      {(["Evidence","Inspection","Verification","View security reports"] as const).map(name =>
        <button key={name} disabled={busy} aria-pressed={tab === name}
          onClick={() => tab === name ? setTab(null) : load(name)}>{name}</button>)}
    </div>
    {busy && <span role="status">Loading report…</span>}
    {error && <p role="alert">{error}</p>}
    {bundle && remediation && tab === "Evidence" &&
      <EvidencePanel runId={run.id} schemaVersion={bundle.schema_version}
        authorizeExport={authorizeExport}
        repoContext={{repo_id:bundle.scope.repo_id, ref:run.ref || "default", base_sha:bundle.scope.base_sha,
          languages:run.inventory?.languages ?? [], frameworks:[], manifests:[], entry_points:[],
          routes:[], declared_ports:[], configs:[], test_roots:[]}}
        findings={findings} coverage={[...bundle.application_security.coverage,...bundle.infrastructure_security.coverage]}
        reviews={remediation.reviews} proposals={remediation.proposals}
        attempts={Array.from(new Set([run.artifact_digest,...remediation.proposals.map(p=>p.artifact_digest)]))
          .filter((digest):digest is string=>!!digest).map(digest=>({
            artifact_digest:digest,attempt:run.attempts,is_current:digest===run.artifact_digest,
            label:digest===run.artifact_digest ? "Reviewed candidate" : "Recorded host proposal",
            review:remediation.reviews.find(r=>r.artifact_digest===digest)
          }))} />}
    {bundle && tab === "Inspection" && <>
      <p>{bundle.scope.target_id ? "Recorded target · " + bundle.scope.target_id : "Code-only run. No infrastructure target was selected."}</p>
      <InspectionFeed observations={observations} scenarioLabel={bundle.scope.target_id ? "Recorded evidence" : "Code only"} />
    </>}
    {remediation && tab === "Verification" && <>
      <p>Run checks and individual finding outcomes are evaluated separately. A finding needs its own evidence.</p>
      <VerificationTable checks={remediation.checks}
        findings={findings.map(f=>({...f,status:remediation.outcomes.some(o=>o.finding_id===f.id && o.status==="fixed_verified") ? "fixed_verified" : "unresolved"}))}
        candidateDigest={run.artifact_digest ?? undefined}
        reviewVerdict={remediation.reviews.find(r=>r.artifact_digest===run.artifact_digest)?.verdict}
        pushAllowed={run.verified && run.state === "awaiting_approval" && !!run.artifact_digest && !run.demo && !run.policy?.delivery_intent} />
    </>}
    {bundle && tab === "View security reports" && <ReportsDrawer bundle={bundle} onClose={() => setTab(null)}
      authorizeExport={authorizeExport}
      authContext={{ requestOwnerId: owner, bundleOwnerId: owner, sessionActive: true }} />}
  </section>;
}
