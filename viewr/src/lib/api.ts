import { evaluateCsrfRecovery, SessionStateManager } from "../console/session";
import type { ReportBundle } from "../console/contracts";
import type { DeploymentTarget } from "../console/TargetSelector";

export const API = import.meta.env.VITE_API_URL ?? "http://localhost:8000";

export type State =
  | "queued"
  | "cloning"
  | "awaiting_approval"
  | "cancelled"
  | "scanning"
  | "patching"
  | "reviewing"
  | "testing"
  | "completed"
  | "failed"
  | "rejected";

export interface Finding {
  id: string;
  rule: string;
  severity: "critical" | "high" | "medium" | "low" | string;
  file: string;
  line: number;
  message: string;
  /** Why CONDUIT leaves this one to a person, or empty if it can fix it. */
  manual?: string;
}

export interface Check {
  name: string;
  command: string;
  status: "passed" | "failed" | "skipped" | "unavailable";
  exit_code: number | null;
  output: string;
}

export interface AttackOutcome {
  normal: "works" | "broken";
  attack: "breached" | "blocked" | "unknown";
  observed: string;
}

export interface Attack {
  title: string;
  kind: string;
  file: string;
  line: number;
  payload: string;
  before: AttackOutcome;
  after: AttackOutcome | null;
}

export interface AttackReport {
  status: "ok" | "unavailable";
  note: string;
  attacks: Attack[];
}

export interface FileChange {
  file: string;
  before: string;
  after: string;
}

export interface PatchAttempt {
  attempt: number;
  diff: string;
  explanation: string;
  files: string[];
  changes?: FileChange[];
  review_verdict?: string | null;
  review_summary?: string;
  tests_passed?: boolean | null;
}

export interface Run {
  artifact_digest?: string | null;
  target_id?: string | null;
  ref?: string | null;
  infrastructure?: { coverage?: {status:string}[]; findings?: {title:string; severity:string; impact?:string}[];
    deployment?: { status: "same" | "other_version" | "other_repo" | "unknown"; repo?: string; commit?: string } } | null;
  inventory?: { status: string; languages?: string[]; manifest_count?: number };
  id: string;
  repo_url: string;
  base_sha: string;
  attempts: number;
  max_attempts?: number;
  patch_history?: PatchAttempt[];
  files: string[];
  local_path?: string | null;
  branch?: string | null;
  commit_sha?: string | null;
  demo: boolean;
  generate_regression_test?: boolean;
  policy: { delivery_intent?: unknown; auto_pr: boolean; actions: string[]; branch_protected?: boolean };
  state: State;
  verified: boolean;
  partial?: boolean;
  error: string;
  pr_url: string | null;
  created_at?: string;
  history: { state: State; at: string; note: string }[];
  scan: { status: string; note: string; unparsed?: string[]; findings: Finding[] } | null;
  patch: { status: string; diff: string; explanation: string; note: string; model?: string; changes?: FileChange[] } | null;
  review: { status: string; verdict: string | null; approved: boolean | null; issues: string[]; summary: string; model?: string } | null;
  tests: { checks: Check[]; remaining_findings?: Finding[] } | null;
  attacks?: AttackReport | null;
}

export const TERMINAL: State[] = ["completed", "failed", "rejected", "cancelled"];

/** True when the run ended because every problem it found is one CONDUIT leaves to a person. */
export const needsManualCheck = ({ state, scan }: Run) =>
  state === "completed" && !!scan?.findings.length && scan.findings.every(f => f.manual);

async function j<T>(r: Response): Promise<T> {
  if (!r.ok) {
    const b = await r.json().catch(() => ({}));
    const d = b.detail;
    throw new Error(
      typeof d === "string" ? d : Array.isArray(d) ? d.map((x: { msg: string }) => x.msg).join("; ") : `Request failed (${r.status})`
    );
  }
  return r.json();
}

export interface Me {
  login: string;
  user_id?: string;
  avatar_url?: string;
  demo: boolean;
  has_token?: boolean;
  csrf: string;
}

export interface Repo {
  full_name: string;
  html_url: string;
  description: string | null;
  language: string | null;
  default_branch: string;
  private: boolean;
  updated_at: string | null;
  source?: "github" | "workspace" | "benchmark";
  local_path?: string;
}

export const session = new SessionStateManager<Run>();

const f = async <T,>(path: string, init: RequestInit = {}): Promise<T> => {
  const doFetch = (token: string) =>
    fetch(`${API}${path}`, {
      credentials: "include",
      ...init,
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": token,
        ...(init.headers ?? {}),
      },
    });

  const token = session.beginRequest(null);
  const { user, csrfToken } = session.getSnapshot();
  const r = await doFetch(csrfToken);
  const recovery = evaluateCsrfRecovery({
    status:r.status, method:init.method ?? "GET",
    isApprovalAction:/\/(approve|approval|reject|pull-request)$/.test(path),
    hasActiveSession:!!user, isGuestSession:!user?.has_token || user.demo,
  });
  if (recovery.action === "refresh_and_retry_once" && session.isCurrentRequest(token)) {
    const response = await fetch(`${API}/api/me`, {credentials:"include"});
    if (response.ok) {
      const fresh: Me = await response.json();
      if (session.isCurrentRequest(token) && user?.user_id && fresh.user_id === user.user_id &&
          fresh.csrf && fresh.csrf !== csrfToken) {
        session.setIdentity(fresh);
        return j<T>(await doFetch(fresh.csrf));
      }
    }
  }
  return j<T>(r);
};

const post = <T,>(path: string, body?: unknown) =>
  f<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });

export const authConfig = () =>
  f<{ github_configured: boolean; pat_supported: boolean; direct_scan: boolean; auto_publish?: boolean; demo_available: boolean; server_token_configured?: boolean }>("/api/auth-config");

export const me = async () => {
  const guard = session.beginRequest(null);
  const m = await f<Me>("/api/me");
  if (!session.isCurrentRequest(guard)) throw new Error("Session changed");
  session.setIdentity(m);
  return m;
};

export const guestLogin = async () => {
  const m = await post<Me>("/auth/guest");
  session.setIdentity(m);
  return m;
};

export const tokenLogin = async (token: string) => {
  const m = await post<Me>("/auth/token", { token });
  session.setIdentity(m);
  return m;
};

export const logout = async () => {
  const result = await post<{ ok: boolean }>("/auth/logout");
  session.logout();
  return result;
};

export const repos = (q = "") => f<Repo[]>(`/api/repositories?q=${encodeURIComponent(q)}`);
export const branchesByUrl = (repo_url: string) =>
  f<string[]>(`/api/repositories/branches-by-url?repo_url=${encodeURIComponent(repo_url)}`);

export const createRun = async (
  repo_url: string,
  ref: string | null,
  auto_pr: boolean,
  generate_regression_test = false,
  target_id?: string
) => {
  if (!session.getSnapshot().csrfToken) await me();
  return post<Run>("/api/runs", { repo_url, ref, auto_pr, generate_regression_test, target_id });
};

export const listTargets = () => f<(DeploymentTarget & { repo_url: string | null })[]>("/api/runs/targets");
export const reportBundle = (id: string) =>
  f<ReportBundle>(`/api/runs/${encodeURIComponent(id)}/report?version=1.0.0`);

export const listRuns = (limit = 20) => f<Run[]>(`/api/runs?limit=${limit}`);
export const getRun = (id: string) => f<Run>(`/api/runs/${id}`);
export const cancelRun = (id: string) => post<{ cancelled: boolean }>(`/api/runs/${id}/cancel`);

export const subscribeRunEvents = (
  id: string,
  onRun: (run: Run) => void,
  onError?: () => void
): (() => void) => {
  if (typeof EventSource === "undefined") {
    onError?.();
    return () => {};
  }
  const es = new EventSource(`${API}/api/runs/${id}/events`, { withCredentials: true });
  es.addEventListener("run", (ev: MessageEvent) => {
    try {
      onRun(JSON.parse(ev.data) as Run);
    } catch {
      // ignore malformed event payload
    }
  });
  es.onerror = () => {
    es.close();
    onError?.();
  };
  return () => es.close();
};

export const approve = (
  id: string,
  actionOrBranch: "pr" | "branch" | "local" | "discard" | string = "pr",
  branchOrMessage?: string,
  messageOrToken?: string,
  token?: string,
  reviewed?: Pick<Run, "base_sha" | "attempts" | "artifact_digest">
) => {
  let action: "pr" | "branch" | "local" | "discard" = "pr";
  let branch: string | undefined = undefined;
  let message: string | undefined = undefined;
  let customToken: string | undefined = token;

  if (["pr", "branch", "local", "discard"].includes(actionOrBranch)) {
    action = actionOrBranch as "pr" | "branch" | "local" | "discard";
    branch = branchOrMessage;
    message = messageOrToken;
  } else {
    // Legacy signature: approve(id, branch, message, token)
    action = "pr";
    branch = actionOrBranch;
    message = branchOrMessage;
    customToken = messageOrToken;
  }

  return post<{ pr_url?: string; branch?: string; status?: string; local_path?: string; pushed?: boolean }>(
    `/api/runs/${id}/approve`,
    { confirm: true, action, branch, message, token: customToken,
      commit_sha: reviewed?.base_sha, attempt: reviewed?.attempts, diff_hash: reviewed?.artifact_digest }
  );
};
