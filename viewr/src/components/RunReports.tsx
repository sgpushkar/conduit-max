import { useState } from "react";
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
  async function load() {
    setBusy(true);
    setError("");
    try {
      const report = await reportBundle(run.id);
      if (report.run_id !== run.id || report.schema_version !== "1.0.0" || (await me()).user_id !== owner)
        throw new Error("Report or session changed. Refresh the run.");
      setBundle(report);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Report unavailable");
    } finally {
      setBusy(false);
    }
  }
  return <section aria-label="Run reports" style={{ padding: 16 }}>
    <button className="btn btn-secondary" disabled={busy} onClick={load}>
      {busy ? "Loading report…" : "View security reports"}
    </button>
    {run.inventory?.languages?.length ? <span> · {run.inventory.languages.join(", ")}</span> : null}
    {run.target_id && <span> · Recorded target {run.target_id}</span>}
    {error && <p role="alert">{error}</p>}
    {bundle && <ReportsDrawer bundle={bundle} onClose={() => setBundle(null)}
      authorizeExport={async () => {
        const current = await reportBundle(run.id);
        return (await me()).user_id === owner && version(current) === version(bundle);
      }}
      authContext={{ requestOwnerId: owner, bundleOwnerId: owner, sessionActive: true }} />}
  </section>;
}
