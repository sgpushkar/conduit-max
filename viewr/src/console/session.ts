export interface SessionUser {
  login: string;
  user_id?: string;
  demo: boolean;
  has_token?: boolean;
  csrf: string;
}

export interface RequestGuardToken {
  generation: number;
  userKey: string | null;
  runId: string | null;
}

export interface SessionSnapshot<TRun = unknown, TApproval = unknown, TStream = unknown> {
  generation: number;
  user: SessionUser | null;
  csrfToken: string;
  activeRunId: string | null;
  selectedAttempt: number | null;
  runs: TRun[];
  approvals: Record<string, TApproval>;
  streamResults: Record<string, TStream>;
}

function deriveUserKey(user: SessionUser | null): string | null {
  if (!user) return null;
  return user.user_id ? `id:${user.user_id}` : `login:${user.login}`;
}

export class SessionStateManager<TRun = unknown, TApproval = unknown, TStream = unknown> {
  private generation = 0;
  private user: SessionUser | null = null;
  private csrfToken = "";
  private activeRunId: string | null = null;
  private selectedAttempt: number | null = null;
  private runs: TRun[] = [];
  private approvals: Record<string, TApproval> = {};
  private streamResults: Record<string, TStream> = {};
  private subscriptionAbort: AbortController | null = null;

  getSnapshot(): SessionSnapshot<TRun, TApproval, TStream> {
    return {
      generation: this.generation,
      user: this.user ? { ...this.user } : null,
      csrfToken: this.csrfToken,
      activeRunId: this.activeRunId,
      selectedAttempt: this.selectedAttempt,
      runs: [...this.runs],
      approvals: { ...this.approvals },
      streamResults: { ...this.streamResults },
    };
  }

  private clearScopedState(): void {
    if (this.subscriptionAbort) {
      this.subscriptionAbort.abort();
      this.subscriptionAbort = null;
    }
    this.csrfToken = "";
    this.activeRunId = null;
    this.selectedAttempt = null;
    this.runs = [];
    this.approvals = {};
    this.streamResults = {};
  }

  setIdentity(nextUser: SessionUser): void {
    const prevKey = deriveUserKey(this.user);
    const nextKey = deriveUserKey(nextUser);

    if (prevKey !== nextKey) {
      this.generation += 1;
      this.clearScopedState();
    }

    this.user = { ...nextUser };
    this.csrfToken = nextUser.csrf;
  }

  logout(): void {
    this.generation += 1;
    this.user = null;
    this.clearScopedState();
  }

  createSubscriptionSignal(): AbortSignal {
    if (this.subscriptionAbort) {
      this.subscriptionAbort.abort();
    }
    this.subscriptionAbort = new AbortController();
    return this.subscriptionAbort.signal;
  }

  setActiveRun(runId: string | null, attempt: number | null = null): void {
    this.activeRunId = runId;
    this.selectedAttempt = attempt;
  }

  setRuns(runs: TRun[]): void {
    this.runs = [...runs];
  }

  setApproval(runId: string, approval: TApproval): void {
    this.approvals = { ...this.approvals, [runId]: approval };
  }

  setStreamResult(runId: string, result: TStream): void {
    this.streamResults = { ...this.streamResults, [runId]: result };
  }

  beginRequest(runId: string | null = this.activeRunId): RequestGuardToken {
    return {
      generation: this.generation,
      userKey: deriveUserKey(this.user),
      runId,
    };
  }

  isCurrentRequest(token: RequestGuardToken): boolean {
    if (token.generation !== this.generation) return false;
    if (token.userKey !== deriveUserKey(this.user)) return false;
    if (token.runId !== null && token.runId !== this.activeRunId) return false;
    return true;
  }

  applyIfCurrent<T>(token: RequestGuardToken, apply: () => T): T | undefined {
    if (!this.isCurrentRequest(token)) return undefined;
    return apply();
  }
}

// --- Migration away from credential-driven auto-PR ---

export function resolveAutoPrSetting(options: {
  hasCredentials: boolean;
  userExplicitlyEnabled?: boolean;
  migrationPauseAutoPr?: boolean;
}): boolean {
  const paused = options.migrationPauseAutoPr ?? true;
  if (paused) {
    // During migration, credentials must never enable auto-PR automatically
    return false;
  }
  return Boolean(options.userExplicitlyEnabled && options.hasCredentials);
}

// --- Restricted CSRF recovery policy ---

export interface CsrfRecoveryContext {
  method: string;
  status: number;
  isApprovalAction: boolean;
  isGuestSession: boolean;
  hasActiveSession: boolean;
}

export type CsrfRecoveryDecision =
  | { action: "refresh_and_retry_once" }
  | { action: "none"; reason: string };

export function evaluateCsrfRecovery(ctx: CsrfRecoveryContext): CsrfRecoveryDecision {
  if (ctx.status !== 403) {
    return { action: "none", reason: "not_403" };
  }
  if (ctx.method.toUpperCase() !== "POST") {
    return { action: "none", reason: "not_post" };
  }
  if (ctx.isApprovalAction) {
    // Never silently retry a denied approval (and never retry as guest)
    return { action: "none", reason: "approval_denial_must_not_retry" };
  }
  if (ctx.isGuestSession || !ctx.hasActiveSession) {
    // Do not auto-mint a guest session to retry a rejected mutation
    return { action: "none", reason: "no_authenticated_session_for_recovery" };
  }
  return { action: "refresh_and_retry_once" };
}
