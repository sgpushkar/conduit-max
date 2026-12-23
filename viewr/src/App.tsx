import { useEffect, useRef, useState } from "react";
import EvaluationDashboard from "./console/EvaluationDashboard";
import type { EvaluationDataset } from "./console/metrics";
import outcomes from "./fixtures/outcomes.json";
import "./console.css";
import "./entry.css";
import LandingPage from "./components/LandingPage";
import LoginPage from "./components/LoginPage";
import Navbar from "./components/Navbar";
import TokenModal from "./components/TokenModal";
import ScannerHero from "./components/ScannerHero";
import PipelineBoard from "./components/PipelineBoard";
import RemediationWorkspace from "./components/RemediationWorkspace";
import ArchitecturePrinciples from "./components/ArchitecturePrinciples";
import PastRuns from "./components/PastRuns";
import RunHistoryPanel from "./components/RunHistoryPanel";
import RunReports from "./components/RunReports";
import {
  Me,
  Run,
  me,
  tokenLogin,
  authConfig,
  createRun,
  getRun,
  listRuns,
  subscribeRunEvents,
  session,
  TERMINAL,
  API,
} from "./lib/api";

const datasets = Object.values(outcomes.datasets) as EvaluationDataset[];

export default function App() {
  const [evaluation, setEvaluation] = useState(false);
  const [dataset, setDataset] = useState(datasets[0]);
  const [user, setUser] = useState<Me | null | undefined>(undefined);
  const [config, setConfig] = useState({ github_configured: false, pat_supported: true, server_token_configured: false, direct_scan: false, auto_publish: false });
  const [isAuthModalOpen, setIsAuthModalOpen] = useState(false);
  const [configLoaded, setConfigLoaded] = useState(false);
  const [signInOpen, setSignInOpen] = useState(window.location.hash === "#sign-in");
  const [activeRun, setActiveRun] = useState<Run | null>(null);
  const [recentRuns, setRecentRuns] = useState<Run[]>([]);
  const [liveMode, setLiveMode] = useState<"sse" | "poll" | "idle">("idle");
  const [busy, setBusy] = useState(false);
  const [globalError, setGlobalError] = useState("");
  const [runtime, setRuntime] = useState<string>("Checking runtime…");

  useEffect(() => {
    let closed = false;
    const check = async () => {
      try {
        const response = await fetch(API + "/api/runtime", {cache: "no-store", signal: AbortSignal.timeout(6000)});
        if (!response.ok) throw new Error();
        const data = await response.json();
        if (!closed) setRuntime(`Worker ${data.worker} · Queue ${data.queue} · Database ${data.database} · Sandbox ${data.sandbox}`);
      } catch {
        if (!closed) setRuntime("Runtime unavailable");
      }
    };
    void check();
    const timer = window.setInterval(check, 15000);
    return () => { closed = true; window.clearInterval(timer); };
  }, []);

  useEffect(() => {
    const onHash = () => setSignInOpen(window.location.hash === "#sign-in");
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    // Signing out later should land on the landing page, not back on the form.
    if (user && signInOpen) {
      window.history.replaceState({}, document.title, window.location.pathname);
      setSignInOpen(false);
    }
  }, [user, signInOpen]);

  useEffect(() => {
    if (!user) return;
    let closed = false;
    const checkOwner = async () => {
      const guard = session.beginRequest(null);
      try {
        const response = await fetch(API + "/api/me", { credentials: "include", cache: "no-store",
          signal: AbortSignal.timeout(5000) });
        if (response.ok && (await response.json()).user_id === user.user_id) {
          if (activeRun?.target_id) await getRun(activeRun.id);
          return;
        }
      } catch { /* access cannot be confirmed */ }
      if (closed || !session.isCurrentRequest(guard)) return;
      session.logout();
      setActiveRun(null);
      setRecentRuns([]);
      setUser(null);
      setIsAuthModalOpen(false);
      setSignInOpen(true);
      window.location.hash = "sign-in";
      setGlobalError("Session or run access changed. Reload to reconnect, or sign in again.");
    };
    window.addEventListener("focus", checkOwner);
    const timer = window.setInterval(checkOwner, 10000);
    return () => {
      closed = true;
      window.removeEventListener("focus", checkOwner);
      window.clearInterval(timer);
    };
  }, [user, activeRun?.id]);

  const pollTimer = useRef<number>();

  const refreshHistory = async () => {
    const guard = session.beginRequest(null);
    try {
      const rows = await listRuns(50);
      session.applyIfCurrent(guard, () => setRecentRuns(rows));
    } catch {
      // ignore if not signed in yet
    }
  };

  const upsertRecentRun = (run: Run) => {
    setRecentRuns((prev) => {
      const existing = prev.find((r) => r.id === run.id);
      const merged =
        run.local_path == null && existing?.local_path
          ? { ...run, local_path: existing.local_path }
          : run;
      return [merged, ...prev.filter((r) => r.id !== run.id)].slice(0, 50);
    });
  };

  const mergeLocalPath = (current: Run | null, latest: Run): Run =>
    current?.id === latest.id && latest.local_path == null && current.local_path
      ? { ...latest, local_path: current.local_path }
      : latest;

  const initializing = useRef(false);
  const initUser = async () => {
    if (initializing.current) return;
    initializing.current = true;
    setUser(undefined);
    setActiveRun(null);
    setRecentRuns([]);
    try {
      const u = await me();
      setUser(u);
      await refreshHistory();
    } catch (err) {
      setUser(null);
      // fetch rejects with a TypeError only when the server cannot be reached; a 401 just means signed out.
      if (err instanceof TypeError)
        setGlobalError(`Unable to reach CONDUIT backend at ${API || window.location.origin}. Ensure orchestr server is running.`);
    } finally {
      initializing.current = false;
    }
  };

  const onSignedIn = () => {
    setGlobalError("");
    void initUser();
  };

  useEffect(() => {
    initUser();
    authConfig()
      .then((cfg) => { setConfigLoaded(true); setConfig({
        github_configured: cfg.github_configured,
        pat_supported: cfg.pat_supported,
        direct_scan: cfg.direct_scan === true,
        auto_publish: cfg.auto_publish === true,
        server_token_configured: Boolean(cfg.server_token_configured),
      }); })
      .catch(() => {});

    // Check for auth callback error query param
    const params = new URLSearchParams(window.location.search);
    const authErr = params.get("auth_error");
    if (authErr) {
      if (authErr === "oauth_not_configured") {
        setGlobalError("GitHub OAuth is not configured in orchestr/.env. Please connect using a Personal Access Token or configure OAuth credentials.");
      } else if (authErr === "access_denied") {
        setGlobalError("GitHub OAuth sign-in was cancelled.");
      } else {
        setGlobalError(`GitHub sign-in error: ${authErr}`);
      }
      window.history.replaceState({}, document.title, window.location.pathname + "#sign-in");
      setSignInOpen(true);
    }
  }, []);

  const fetchedEndStateRef = useRef<string | null>(null);

  // Stream live run telemetry via SSE with polling fallback
  useEffect(() => {
    if (!activeRun) {
      fetchedEndStateRef.current = null;
      setLiveMode("idle");
      return;
    }

    const guard = session.beginRequest(null);
    let closed = false;

    if (TERMINAL.includes(activeRun.state) || activeRun.state === "awaiting_approval") {
      setLiveMode("idle");
      const transitionKey = `${activeRun.id}:${activeRun.state}`;
      if (fetchedEndStateRef.current === transitionKey) return;
      fetchedEndStateRef.current = transitionKey;
      getRun(activeRun.id)
        .then((latest) => {
          if (closed || !session.isCurrentRequest(guard)) return;
          setActiveRun((current) => (current?.id === latest.id ? latest : current));
          upsertRecentRun(latest);
        })
        .catch(() => {});
      return () => {
        closed = true;
      };
    }

    fetchedEndStateRef.current = null;
    const reconcile = async () => {
      try {
        const latest = await getRun(activeRun.id);
        if (closed || !session.isCurrentRequest(guard)) return;
        setActiveRun((current) => mergeLocalPath(current, latest));
        upsertRecentRun(latest);
      } catch {
        if (closed || !session.isCurrentRequest(guard)) return;
        setActiveRun(null);
        setRecentRuns([]);
        setGlobalError("Run unavailable. Refresh your session and check access.");
      }
    };
    const startPolling = () => {
      if (closed || !session.isCurrentRequest(guard)) return;
      setLiveMode("poll");
      window.clearInterval(pollTimer.current);
      pollTimer.current = window.setInterval(reconcile, 1500);
    };

    setLiveMode("sse");
    pollTimer.current = window.setInterval(reconcile, 10000);
    const unsub = subscribeRunEvents(
      activeRun.id,
      (latest) => {
        if (closed || !session.isCurrentRequest(guard)) return;
        setActiveRun((current) => mergeLocalPath(current, latest));
        upsertRecentRun(latest);
      },
      startPolling
    );

    return () => {
      closed = true;
      unsub();
      window.clearInterval(pollTimer.current);
    };
  }, [activeRun?.id, activeRun?.state]);

  const handleLaunch = async (
    repoUrl: string,
    branch: string,
    autoPr: boolean,
    patToken?: string,
    generateRegressionTest = false,
    targetId?: string
  ) => {
    setBusy(true);
    setGlobalError("");
    try {
      // If a custom token was entered in this run, authenticate session first
      if (patToken) {
        const u = await tokenLogin(patToken);
        setActiveRun(null);
        setRecentRuns([]);
        setUser(u);
        await refreshHistory();
      }
      const launchGuard = session.beginRequest(null);
      const newRun = await createRun(repoUrl, branch || null, autoPr, generateRegressionTest, targetId);
      if (!session.isCurrentRequest(launchGuard)) return;
      setActiveRun(newRun);
      upsertRecentRun(newRun);
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : "Failed to launch remediation pipeline");
    } finally {
      setBusy(false);
    }
  };

  const currentSession = session.beginRequest(null);
  const updateRun = (updated: Run) => {
    session.applyIfCurrent(currentSession, () => {
      setActiveRun(current => current?.id === updated.id ? updated : current);
      upsertRecentRun(updated);
    });
  };
  if (user === undefined) return <div className="entry-loading" role="status">Opening CONDUIT…</div>;
  if (!user) return signInOpen
    ? <LoginPage oauthConfigured={config.github_configured} sampleOnly={configLoaded && !config.direct_scan}
        error={globalError} onSuccess={onSignedIn} />
    : <LandingPage onSuccess={onSignedIn} />;

  return (
    <div className="app-root">
      <Navbar
        user={user}
        onOpenAuth={() => setIsAuthModalOpen(true)}
        onUserUpdate={initUser}
        runtime={runtime}
      >
        <nav className="console-switch" aria-label="Security console">
          <button aria-pressed={!evaluation} onClick={() => setEvaluation(false)}>Run workspace</button>
          <button aria-pressed={evaluation} onClick={() => setEvaluation(true)}>Evaluation dashboard</button>
        </nav>
        <RunHistoryPanel
          runs={recentRuns}
          activeRunId={activeRun?.id}
          onSelectRun={(r) => { setActiveRun(r); setEvaluation(false); }}
        />
      </Navbar>

      <div className="app-main">
      <main className="app-container">
        {evaluation && <div className="console-stack">
          <p>Benchmark fixtures only. These scores describe labeled examples, not your repository or live runs.</p>
          <EvaluationDashboard dataset={dataset} datasets={datasets}
            onSelectDataset={id => setDataset(datasets.find(d => d.id === id) ?? datasets[0])} />
        </div>}
        <div hidden={evaluation}>
        <div className="console-stack">
        {/* Hidden, not unmounted, so the form keeps its values for the next scan. */}
        <div hidden={!!activeRun}>
          <ScannerHero key={JSON.stringify([user?.user_id,config.direct_scan])}
            fixtureOnly={!config.direct_scan || !user?.has_token}
            allowAutoPublish={config.auto_publish}
            user={user}
            onLaunch={handleLaunch}
            busy={busy}
            onOpenAuth={() => setIsAuthModalOpen(true)}
            serverTokenConfigured={config.server_token_configured}
          />
          {user?.has_token && <PastRuns runs={recentRuns} onSelectRun={(r) => { setActiveRun(r); window.scrollTo(0, 0); }} />}
        </div>

        {globalError && (
          <div className="alert-error" role="alert">
            <span>{globalError}</span>
          </div>
        )}


        {activeRun && (
          <div style={{ display: "flex", flexDirection: "column", gap: 32 }}>
            <PipelineBoard key={`pipeline-${activeRun.id}`}
              run={activeRun}
              liveMode={liveMode}
              onRunUpdate={updateRun}
              onNewScan={() => setActiveRun(null)}
            />
            {user?.user_id && (TERMINAL.includes(activeRun.state) || activeRun.state === "awaiting_approval") &&
              <RunReports key={JSON.stringify([user.user_id, activeRun.id, activeRun.state, activeRun.attempts])}
                run={activeRun} owner={user.user_id} />}
            <RemediationWorkspace key={`workspace-${activeRun.id}`}
              run={activeRun}
              onRunUpdate={updateRun}
              onReset={() => setActiveRun(null)}
              onOpenAuth={() => setIsAuthModalOpen(true)}
            />
          </div>
        )}

        <ArchitecturePrinciples />
        </div>
        </div>
      </main>
      </div>

      <TokenModal
        isOpen={isAuthModalOpen}
        onClose={() => setIsAuthModalOpen(false)}
        onSuccess={onSignedIn}
        oauthConfigured={config.github_configured}
        user={user}
      />
    </div>
  );
}
