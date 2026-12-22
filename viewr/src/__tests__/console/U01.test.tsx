import { describe, expect, it } from "vitest";
import legacyFixture from "../../fixtures/legacy.json";
import {
  checkSchemaCompatibility,
  evaluateActionGate,
  LegacyRun,
  mapLegacyRun,
  redactSensitiveText,
} from "../../console/contracts";
import {
  evaluateCsrfRecovery,
  resolveAutoPrSetting,
  SessionStateManager,
} from "../../console/session";

describe("U01 contract and identity adapters", () => {
  it("maps legacy snapshots safely and blocks historical delivery approval", () => {
    const adapted = mapLegacyRun(legacyFixture as unknown as LegacyRun);

    expect(adapted.legacy).toBe(true);
    expect(adapted.state).toBe("scanning_app");
    expect(adapted.display_state_note).toMatch(/scanning_app/);
    expect(adapted.historical_approval_allowed).toBe(false);
    expect(adapted.can_authorize_delivery).toBe(false);
    expect(adapted.actions_blocked).toBe(true);
    expect(adapted.policy_auto_pr).toBe(false);

    // String evidence is marked legacy and redacted
    expect(adapted.evidence_refs[0].source_type).toBe("legacy");
    expect(adapted.evidence_refs[0].limitations).toContain("legacy_unstructured_evidence");
    expect(adapted.history[1].note).not.toContain("ghp_");

    // Legacy 'unavailable' maps to 'not_performed' with source reason
    const unavailableCheck = adapted.checks.find((c) => c.status === "not_performed");
    expect(unavailableCheck).toBeDefined();
    expect(unavailableCheck?.reason).toBe("legacy_status: unavailable");
  });

  it("accepts contract 1.x.y and blocks unknown major or invalid schema versions", () => {
    expect(checkSchemaCompatibility("1.0.0").ok).toBe(true);
    expect(checkSchemaCompatibility("1.2.3")).toEqual({
      ok: true,
      parsed: { raw: "1.2.3", major: 1, minor: 2, patch: 3 },
      minorUpgrade: true,
    });

    const major2 = checkSchemaCompatibility("2.0.0");
    expect(major2.ok).toBe(false);
    if (!major2.ok) expect(major2.actionsBlocked).toBe(true);

    const major0 = checkSchemaCompatibility("0.9.0");
    expect(major0.ok).toBe(false);

    const bad = checkSchemaCompatibility("not-a-version");
    expect(bad.ok).toBe(false);
  });

  it("blocks actions on unknown major, legacy history, stale attempt, inactive target, or missing proof", () => {
    expect(
      evaluateActionGate({
        schemaVersion: "1.0.0",
        isLegacy: false,
        isStaleAttempt: false,
        targetRequired: false,
        targetActive: false,
        hasRequiredProof: true,
      }).allowed
    ).toBe(true);

    const blocked = evaluateActionGate({
      schemaVersion: "2.0.0",
      isLegacy: false,
      isStaleAttempt: true,
      targetRequired: true,
      targetActive: false,
      hasRequiredProof: false,
    });
    expect(blocked.allowed).toBe(false);
    expect(blocked.reasons.length).toBe(4);

    const legacyBlocked = evaluateActionGate({
      schemaVersion: "1.0.0",
      isLegacy: true,
      isStaleAttempt: false,
      targetRequired: false,
      targetActive: false,
      hasRequiredProof: true,
    });
    expect(legacyBlocked.allowed).toBe(false);
    expect(legacyBlocked.reasons).toContain("legacy_history_cannot_authorize_delivery");
  });

  it("discards stale data, credentials, and aborts subscriptions on account switch and logout", () => {
    const session = new SessionStateManager<{ id: string }, { verdict: string }, { seq: number }>();

    session.setIdentity({ login: "alice", user_id: "u1", demo: false, csrf: "csrf-alice" });
    const aliceSignal = session.createSubscriptionSignal();
    session.setActiveRun("run-a", 2);
    session.setRuns([{ id: "run-a" }]);
    session.setApproval("run-a", { verdict: "approved" });
    session.setStreamResult("run-a", { seq: 5 });

    const aliceReq = session.beginRequest("run-a");

    // Switch to bob
    session.setIdentity({ login: "bob", user_id: "u2", demo: false, csrf: "csrf-bob" });

    expect(aliceSignal.aborted).toBe(true);
    const bobSnap = session.getSnapshot();
    expect(bobSnap.user?.login).toBe("bob");
    expect(bobSnap.csrfToken).toBe("csrf-bob");
    expect(bobSnap.activeRunId).toBeNull();
    expect(bobSnap.selectedAttempt).toBeNull();
    expect(bobSnap.runs).toEqual([]);
    expect(bobSnap.approvals).toEqual({});
    expect(bobSnap.streamResults).toEqual({});

    // Late response from alice must be ignored
    expect(session.isCurrentRequest(aliceReq)).toBe(false);
    const applied = session.applyIfCurrent(aliceReq, () => {
      session.setRuns([{ id: "leaked-run" }]);
      return true;
    });
    expect(applied).toBeUndefined();
    expect(session.getSnapshot().runs).toEqual([]);

    // Logout clears bob too
    const bobSignal = session.createSubscriptionSignal();
    session.logout();
    expect(bobSignal.aborted).toBe(true);
    expect(session.getSnapshot().user).toBeNull();
    expect(session.getSnapshot().csrfToken).toBe("");
  });

  it("forces auto_pr to false during migration even when credentials are present", () => {
    expect(resolveAutoPrSetting({ hasCredentials: true, userExplicitlyEnabled: true })).toBe(false);
    expect(resolveAutoPrSetting({ hasCredentials: true, userExplicitlyEnabled: false })).toBe(false);
    expect(
      resolveAutoPrSetting({
        hasCredentials: true,
        userExplicitlyEnabled: true,
        migrationPauseAutoPr: false,
      })
    ).toBe(true);
  });

  it("restricts CSRF recovery to safe authenticated POSTs and never retries denied approvals as guest", () => {
    expect(
      evaluateCsrfRecovery({
        method: "POST",
        status: 403,
        isApprovalAction: false,
        isGuestSession: false,
        hasActiveSession: true,
      }).action
    ).toBe("refresh_and_retry_once");

    expect(
      evaluateCsrfRecovery({
        method: "POST",
        status: 403,
        isApprovalAction: true,
        isGuestSession: false,
        hasActiveSession: true,
      }).action
    ).toBe("none");

    expect(
      evaluateCsrfRecovery({
        method: "POST",
        status: 403,
        isApprovalAction: false,
        isGuestSession: true,
        hasActiveSession: true,
      }).action
    ).toBe("none");

    expect(
      evaluateCsrfRecovery({
        method: "GET",
        status: 403,
        isApprovalAction: false,
        isGuestSession: false,
        hasActiveSession: true,
      }).action
    ).toBe("none");
  });

  it("redacts sensitive token patterns from text", () => {
    const cleaned = redactSensitiveText("Authorization: Bearer abc.def.ghi token=ghp_1234567890abcdefghijklmnop");
    expect(cleaned).not.toContain("abc.def.ghi");
    expect(cleaned).not.toContain("ghp_");
    expect(cleaned).toContain("[REDACTED]");
  });
});
