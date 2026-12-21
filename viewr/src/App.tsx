import { useEffect, useRef, useState } from "react";
import Navbar from "./components/Navbar";
import TokenModal from "./components/TokenModal";
import ScannerHero from "./components/ScannerHero";
import PipelineBoard from "./components/PipelineBoard";
import RemediationWorkspace from "./components/RemediationWorkspace";
import ArchitecturePrinciples from "./components/ArchitecturePrinciples";
import RunHistoryPanel from "./components/RunHistoryPanel";
import RunReports from "./components/RunReports";
import {
  Me,
  Run,
  me,
  guestLogin,
  tokenLogin,
  authConfig,
  createRun,
  getRun,
  listRuns,
  subscribeRunEvents,
  TERMINAL,
  API,
} from "./lib/api";

export default function App() {
  const [user, setUser] = useState<Me | null | undefined>(undefined);
  const [config, setConfig] = useState({ github_configured: false, pat_supported: true, server_token_configured: false });
  const [isAuthModalOpen, setIsAuthModalOpen] = useState(false);
  const [activeRun, setActiveRun] = useState<Run | null>(null);
  const [recentRuns, setRecentRuns] = useState<Run[]>([]);
  const [liveMode, setLiveMode] = useState<"sse" | "poll" | "idle">("idle");
  const [busy, setBusy] = useState(false);
  const [globalError, setGlobalError] = useState("");

  const pollTimer = useRef<number>();

  const refreshHistory = async () => {
    try {
      const rows = await listRuns(15);
      setRecentRuns(rows);
    } catch {
      // ignore if not signed in yet
    }
  };

  const upsertRecentRun = (run: Run) => {
    setRecentRuns((prev) => [run, ...prev.filter((r) => r.id !== run.id)].slice(0, 15));
  };

  const initUser = async () => {
    setActiveRun(null);
    setRecentRuns([]);
    try {
      const u = await me();
      setUser(u);
      await refreshHistory();
    } catch {
      // Auto-initialize guest analyst session for instant public repo scanning
      try {
        const guest = await guestLogin();
        setUser(guest);
        await refreshHistory();
      } catch (err) {
        setUser(null);
        setGlobalError(`Unable to reach CONDUIT backend at ${API}. Ensure orchestr server is running.`);
      }
    }
  };

  useEffect(() => {
    initUser();
    authConfig()
      .then((cfg) => setConfig({
        github_configured: cfg.github_configured,
        pat_supported: cfg.pat_supported,
        server_token_configured: Boolean(cfg.server_token_configured),
      }))
      .catch(() => {});

    // Check for auth callback error query param
    const params = new URLSearchParams(window.location.search);
    const authErr = params.get("auth_error");
    if (authErr) {
      if (authErr === "oauth_not_configured") {
        setGlobalError("GitHub OAuth is not configured in orchestr/.env. Please connect using a Personal Access Token or configure OAuth credentials.");
        setIsAuthModalOpen(true);
      } else if (authErr === "access_denied") {
        setGlobalError("GitHub OAuth sign-in was cancelled.");
      } else {
        setGlobalError(`GitHub sign-in error: ${authErr}`);
      }
      window.history.replaceState({}, document.title, window.location.pathname);
    }
  }, []);

  // Stream live run telemetry via SSE with polling fallback
  useEffect(() => {
    if (!activeRun || TERMINAL.includes(activeRun.state) || activeRun.state === "awaiting_approval") {
      setLiveMode("idle");
      return;
    }

    let closed = false;
    const reconcile = async () => {
      try {
        const latest = await getRun(activeRun.id);
        if (closed) return;
        setActiveRun(latest);
        upsertRecentRun(latest);
      } catch {
        if (closed) return;
        setActiveRun(null);
        setRecentRuns([]);
        setGlobalError("Run unavailable. Refresh your session and check access.");
      }
    };
    const startPolling = () => {
      if (closed) return;
      setLiveMode("poll");
      window.clearInterval(pollTimer.current);
      pollTimer.current = window.setInterval(reconcile, 1500);
    };

    setLiveMode("sse");
    pollTimer.current = window.setInterval(reconcile, 10000);
    const unsub = subscribeRunEvents(
      activeRun.id,
      (latest) => {
        if (closed) return;
        setActiveRun(latest);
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
        setUser(u);
      }
      const newRun = await createRun(repoUrl, branch || null, autoPr, generateRegressionTest, targetId);
      setActiveRun(newRun);
      upsertRecentRun(newRun);
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : "Failed to launch remediation pipeline");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="app-root">
      <Navbar
        user={user}
        onOpenAuth={() => setIsAuthModalOpen(true)}
        onUserUpdate={initUser}
      />

      <main className="app-container">
        {globalError && (
          <div className="alert-error" role="alert" style={{ maxWidth: 980, margin: "0 auto", width: "100%" }}>
            <span>{globalError}</span>
          </div>
        )}

        <ScannerHero
          user={user}
          onLaunch={handleLaunch}
          busy={busy}
          onOpenAuth={() => setIsAuthModalOpen(true)}
          serverTokenConfigured={config.server_token_configured}
        />

        <RunHistoryPanel
          runs={recentRuns}
          activeRunId={activeRun?.id}
          onSelectRun={(r) => setActiveRun(r)}
        />

        {activeRun && (
          <div style={{ display: "flex", flexDirection: "column", gap: 32 }}>
            <PipelineBoard
              run={activeRun}
              liveMode={liveMode}
              onRunUpdate={(updated) => {
                setActiveRun(updated);
                upsertRecentRun(updated);
              }}
            />
            {user?.user_id && (TERMINAL.includes(activeRun.state) || activeRun.state === "awaiting_approval") &&
              <RunReports key={JSON.stringify([user.user_id, activeRun.id, activeRun.state, activeRun.attempts])}
                run={activeRun} owner={user.user_id} />}
            <RemediationWorkspace
              run={activeRun}
              onRunUpdate={(updated) => {
                setActiveRun(updated);
                upsertRecentRun(updated);
              }}
              onReset={() => setActiveRun(null)}
              onOpenAuth={() => setIsAuthModalOpen(true)}
            />
          </div>
        )}

        <ArchitecturePrinciples />
      </main>

      <TokenModal
        isOpen={isAuthModalOpen}
        onClose={() => setIsAuthModalOpen(false)}
        onSuccess={initUser}
        oauthConfigured={config.github_configured}
        user={user}
      />
    </div>
  );
}
