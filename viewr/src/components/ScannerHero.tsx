import { useState, useEffect } from "react";
import {
  GitBranch,
  Play,
  Sparkles,
  Loader2,
  GitPullRequest,
  Search,
  Shield,
  ChevronDown,
  ChevronUp,
  Lock,
  FolderGit2,
  Github,
  HardDrive,
  Globe,
} from "lucide-react";
import { branchesByUrl, listTargets, Me, Repo } from "../lib/api";
import { resolveAutoPrSetting } from "../../../sukant/console/session";
import TargetManagerModal from "../../../sukant/console/TargetManagerModal";
import TargetSelector from "../../../sukant/console/TargetSelector";
import RepoExplorerModal from "./RepoExplorerModal";

interface ScannerHeroProps {
  user: Me | null | undefined;
  onLaunch: (
    repoUrl: string,
    branch: string,
    autoPr: boolean,
    patToken?: string,
    generateRegressionTest?: boolean,
    targetId?: string
  ) => Promise<void>;
  busy: boolean;
  onOpenAuth: () => void;
  serverTokenConfigured?: boolean;
  fixtureOnly?: boolean;
  allowAutoPublish?: boolean;
}

const PRESETS = [
  { label: "Node/Express Testbed", url: "https://github.com/sgpushkar/Vulnerability-repo_test", branch: "main" },
  { label: "OWASP NodeGoat", url: "https://github.com/OWASP/NodeGoat", branch: "master" },
  { label: "Pallets Flask", url: "https://github.com/pallets/flask", branch: "main" },
  { label: "Gin Framework", url: "https://github.com/gin-gonic/gin", branch: "master" },
];

export default function ScannerHero({ user, onLaunch, busy, onOpenAuth, serverTokenConfigured = false, fixtureOnly = false, allowAutoPublish = false }: ScannerHeroProps) {
  const [repoUrl, setRepoUrl] = useState(fixtureOnly ? "https://github.com/conduit-demo/vulnerable-fixture" : PRESETS[0].url);
  const [branch, setBranch] = useState("main");
  const [branchesList, setBranchesList] = useState<string[]>(["main"]);
  const [autoPr, setAutoPr] = useState(false);
  const [manager, setManager] = useState(false);
  const [targetError, setTargetError] = useState(false);
  const [targets, setTargets] = useState<Awaited<ReturnType<typeof listTargets>>>([]);
  const [targetId, selectTarget] = useState<string | null>(null);
  const available = targets.filter(t => t.repo_url === repoUrl.trim());
  const [generateRegressionTest, setGenerateRegressionTest] = useState(false);

  useEffect(() => {
    let active = true;
    selectTarget(null);
    setTargets([]);
    setManager(false);
    setTargetError(false);
    setAutoPr(false);
    if (user?.has_token && !user.demo) {
      listTargets().then(rows => { if (active) setTargets(rows); }).catch(() => { if (active) setTargetError(true); });
    }
    return () => { active = false; };
  }, [user?.user_id, user?.has_token, user?.demo]);
  useEffect(() => { selectTarget(null); }, [repoUrl, branch]);
  const [fetchingBranches, setFetchingBranches] = useState(false);
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [customPat, setCustomPat] = useState("");
  const [isExplorerOpen, setIsExplorerOpen] = useState(false);
  const [selectedRepo, setSelectedRepo] = useState<Repo | null>(null);

  // Auto-fetch branches when repoUrl changes
  useEffect(() => {
    if (!repoUrl || !repoUrl.startsWith("http")) return;
    let cancelled = false;
    const t = setTimeout(async () => {
      setFetchingBranches(true);
      try {
        const b = await branchesByUrl(repoUrl.trim());
        if (cancelled) return;
        if (b && b.length > 0) {
          setBranchesList(b);
          if (!b.includes(branch)) {
            setBranch(b[0]);
          }
        }
      } catch {
        if (cancelled) return;
        setBranchesList(["main", "master"]);
      } finally {
        if (!cancelled) setFetchingBranches(false);
      }
    }, 600);
    return () => {
      cancelled = true;
      clearTimeout(t);
      setFetchingBranches(false); // the cancelled lookup will not clear it
    };
  }, [repoUrl]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!repoUrl.trim() || busy) return;
    const canAutoPr = resolveAutoPrSetting({
      hasCredentials: Boolean(user?.has_token || customPat.trim()),
      userExplicitlyEnabled: autoPr, migrationPauseAutoPr: fixtureOnly || !allowAutoPublish || !!targetId
    });
    const args = [repoUrl.trim(), branch, canAutoPr, customPat.trim() || undefined, generateRegressionTest] as const;
    if (targetId) onLaunch(...args, targetId);
    else onLaunch(...args);
  };

  const selectPreset = (p: typeof PRESETS[number]) => {
    setRepoUrl(p.url);
    setBranch(p.branch);
    setSelectedRepo(null);
  };

  const handleSelectRepo = (r: Repo) => {
    setSelectedRepo(r);
    setRepoUrl(r.html_url);
    if (r.default_branch) {
      setBranch(r.default_branch);
    }
  };

  return (
    <section className="hero-section" id="scanner-hero">
      <div className="hero-top">
        <h1 className="hero-title">Repository & infrastructure</h1>
        <p className="hero-subtitle">Scan code, review recorded evidence and verify patches.</p>
      </div>

      {/* COMMAND CONSOLE CARD */}
      <div className="scan-card" style={{ width: "100%", textAlign: "left" }}>
        <div className="scan-header">
          <div className="scan-header-left">
            <div>
              <h2 className="scan-header-title">Repository</h2>
              <p className="scan-header-desc">{fixtureOnly ? "Bundled fixture only. Remote runs and automated publication are paused." : "Enter a Git URL or pick a repository"}</p>
            </div>
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <button
              type="button"
              className="btn-secondary"
              onClick={() => setIsExplorerOpen(true)}
              id="btn-browse-repos" disabled={fixtureOnly}
            >
              <FolderGit2 size={13} />
              <span>Browse</span>
            </button>
          </div>
        </div>

        {/* Selected Repo Pill Banner */}
        {selectedRepo && (
          <div
            style={{
              background: "rgba(255, 255, 255, 0.02)",
              border: "1px solid var(--border-hover)",
              borderRadius: 10,
              padding: "10px 14px",
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: 12,
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
              {selectedRepo.source === "workspace" ? (
                <HardDrive size={15} color="var(--emerald)" />
              ) : selectedRepo.source === "github" ? (
                <Github size={15} color="var(--accent)" />
              ) : (
                <FolderGit2 size={15} color="var(--amber)" />
              )}
              <div>
                <span style={{ fontSize: "13px", fontWeight: 600, color: "var(--fg-main)" }}>
                  {selectedRepo.full_name}
                </span>
                {selectedRepo.description && (
                  <span style={{ fontSize: "12px", color: "var(--fg-muted)", marginLeft: 8 }}>
                    — {selectedRepo.description.slice(0, 70)}...
                  </span>
                )}
              </div>
            </div>
            <button
              type="button"
              onClick={() => setIsExplorerOpen(true)}
              style={{ fontSize: "11px", color: "var(--accent)", textDecoration: "underline" }}
            >
              Change
            </button>
          </div>
        )}

        {/* Quick Benchmarks */}
        {!fixtureOnly && <div className="presets-bar">
          <span className="presets-label">Quick Benchmarks:</span>
          {PRESETS.map((p) => (
            <button
              type="button"
              key={p.label}
              className="preset-chip"
              onClick={() => selectPreset(p)}
              disabled={busy}
            >
              {p.label}
            </button>
          ))}
        </div>}

        <TargetManagerModal recordingsOnly isOpen={manager} onClose={() => setManager(false)}
          isOwner={Boolean(user?.has_token && !user.demo)} targets={targets} />
        <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <details className="scope-options">
            <summary>{targetId ? "Code + recorded infrastructure · " + targetId : "Code only · Deployment targets"}</summary>
            {targetError && <p role="alert">Target list unavailable. Only code analysis is available.</p>}
            <TargetSelector repoUrl={repoUrl} refName={branch} targets={fixtureOnly ? [] : available}
              selectedTargetId={targetId} onSelectTarget={id => { selectTarget(id); setAutoPr(false); }}
              onOpenManager={() => setManager(true)} isGuest={!user?.has_token && !user?.demo} isDemo={Boolean(user?.demo)} />
          </details>
          <div className="input-grid">
            <div className="input-group">
              <label className="input-label" htmlFor="repo-url-input">
                <span>Repository URL</span>
                <span style={{ fontSize: "11px", color: "var(--fg-dim)" }}>HTTPS Git URI</span>
              </label>
              <div className="input-box-wrapper">
                <Search size={15} className="input-icon" />
                <input
                  id="repo-url-input"
                  className="text-input"
                  type="url"
                  placeholder="https://github.com/owner/repository"
                  value={repoUrl} readOnly={fixtureOnly}
                  onChange={(e) => {
                    setRepoUrl(e.target.value);
                    setSelectedRepo(null);
                  }}
                  disabled={busy}
                  required
                />
              </div>
            </div>

            <div className="input-group">
              <label className="input-label" htmlFor="branch-select">
                <span>Target Branch</span>
                {fetchingBranches && (
                  <span style={{ display: "inline-flex", alignItems: "center", gap: 4, fontSize: "11px", color: "var(--accent)" }}>
                    <Loader2 size={10} className="spin" /> detecting
                  </span>
                )}
              </label>
              <div className="input-box-wrapper">
                <GitBranch size={15} className="input-icon" />
                <select
                  id="branch-select"
                  className="select-input"
                  value={branch}
                  onChange={(e) => setBranch(e.target.value)}
                  disabled={busy || fixtureOnly || fetchingBranches}
                >
                  {branchesList.map((b) => (
                    <option key={b} value={b}>
                      {b}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          </div>

          {/* ADVANCED SETTINGS ACCORDION */}
          <div className="settings-drawer">
            <button
              type="button"
              className="settings-toggle"
              onClick={() => setShowAdvanced(!showAdvanced)}
            >
              <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
                <Lock size={13} color="var(--accent)" />
                <span>Options & Credentials</span>
              </span>
              {showAdvanced ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
            </button>

            {showAdvanced && (
              <div className="options-row">
                <label className="checkbox-card" htmlFor="check-auto-pr">
                  <input
                    id="check-auto-pr"
                    type="checkbox"
                    checked={autoPr}
                    disabled={busy || fixtureOnly || !allowAutoPublish || !!targetId}
                    onChange={(e) => setAutoPr(e.target.checked)}
                  />
                  <div className="checkbox-text">
                    <b>Autonomous Pull Request</b>
                    <small>Push a verified <code>conduit/*</code> branch and open a PR immediately once review and tests pass.</small>
                  </div>
                </label>

                <label className="checkbox-card" htmlFor="check-regression-test">
                  <input
                    id="check-regression-test"
                    type="checkbox"
                    checked={generateRegressionTest}
                    onChange={(e) => setGenerateRegressionTest(e.target.checked)}
                    disabled={busy}
                  />
                  <div className="checkbox-text">
                    <b>Generate Regression Test</b>
                    <small>Instruct the Coder agent to include a targeted unit test covering the remediated vulnerability.</small>
                  </div>
                </label>

                {fixtureOnly ? <small>Fixture runs use no GitHub credentials.</small> : user?.has_token ? (
                  <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: "13px", color: "var(--emerald)", padding: "10px 4px" }}>
                    <Shield size={15} />
                    <span>Connected as <b>@{user.login}</b> — Full repository access enabled for private cloning &amp; PR creation.</span>
                  </div>
                ) : (
                  <div style={{ display: "flex", flexDirection: "column", gap: 8, flex: 1 }}>
                    <div className="input-group">
                      <label className="input-label" htmlFor="custom-pat-input">
                        <span>Personal Access Token</span>
                        <button
                          type="button"
                          onClick={onOpenAuth}
                          style={{ color: "var(--accent)", fontSize: "11px", display: "inline-flex", alignItems: "center", gap: 4 }}
                        >
                          <Github size={11} />
                          <span>Continue with GitHub</span>
                        </button>
                      </label>
                      <input
                        id="custom-pat-input"
                        type="password"
                        className="text-input"
                        placeholder="ghp_... (needed for private repos or auto-PR)"
                        value={customPat}
                        onChange={(e) => setCustomPat(e.target.value)}
                        disabled={busy}
                      />
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>

          {/* LAUNCH BAR */}
          <div className="launch-bar">
            <label style={{ display: "inline-flex", alignItems: "center", gap: 8, fontSize: "12px", color: "var(--fg-muted)", cursor: "pointer" }}>
              <input
                type="checkbox"
                checked={autoPr}
                disabled={busy || fixtureOnly || !allowAutoPublish || !!targetId}
                onChange={(e) => setAutoPr(e.target.checked)}
                style={{ accentColor: "#ededef" }}
              />
              <span>Auto-raise PR to <code>{branch || "main"}</code> when verified</span>
              {autoPr && !user?.has_token && !customPat.trim() && !serverTokenConfigured && (
                <button
                  type="button"
                  onClick={onOpenAuth}
                  style={{ color: "var(--amber)", fontSize: "11px", textDecoration: "underline" }}
                >
                  Connect GitHub / PAT
                </button>
              )}
            </label>

            <button
              id="btn-launch-pipeline"
              type="submit"
              className="btn-primary"
              disabled={busy || !repoUrl.trim()}
            >
              {busy ? (
                <>
                  <Loader2 size={15} className="spin" />
                  <span>Remediating...</span>
                </>
              ) : (
                <>
                  <Play size={14} fill="currentColor" />
                  <span>Launch Remediation</span>
                </>
              )}
            </button>
          </div>
        </form>
      </div>

      <RepoExplorerModal
        isOpen={isExplorerOpen}
        onClose={() => setIsExplorerOpen(false)}
        onSelectRepo={handleSelectRepo}
        user={user}
        onOpenAuth={onOpenAuth}
      />
    </section>
  );
}
