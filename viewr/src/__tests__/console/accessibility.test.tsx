import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import ApprovalPanel from "../../console/ApprovalPanel";
import { CONTRACT_SCHEMA_VERSION, PipelineEvent } from "../../console/contracts";
import { ALL_AGENTS, applyPipelineEvent, createInitialStreamState } from "../../console/events";
import PipelineStatus from "../../console/PipelineStatus";
import TargetManagerModal from "../../console/TargetManagerModal";
import TargetSelector, { DeploymentTarget } from "../../console/TargetSelector";

afterEach(() => {
  cleanup();
});

const SAMPLE_TARGET: DeploymentTarget = {
  target_id: "tgt-prod-1",
  label: "Production Read-Only",
  mode: "read_only",
  status: "active",
  allowed_domains: ["prod.example.internal"],
  allowed_ports: [443],
  allowed_config_paths: ["/etc/nginx/sites-enabled"],
  last_heartbeat_at: "2026-12-22T00:00:00Z",
  policy_revision: 1,
  token_generation: 1,
};

function makeEvent(overrides: Partial<PipelineEvent> & { seq: number }): PipelineEvent {
  return {
    schema_version: CONTRACT_SCHEMA_VERSION,
    run_id: "run-a11y",
    at: "2026-12-22T01:00:00Z",
    type: "agent_end",
    state: "scanning_app",
    summary_redacted: `Event ${overrides.seq}`,
    evidence_refs: [],
    ...overrides,
  };
}

describe("Console cross-component accessibility", () => {
  it("supports Escape-to-close and accessible dialog/form labels on TargetManagerModal", () => {
    const onClose = vi.fn();
    render(
      <TargetManagerModal
        isOpen
        onClose={onClose}
        targets={[SAMPLE_TARGET]}
        isOwner
        onRegister={() => ({ target: SAMPLE_TARGET, oneUseSetupToken: "tok-once" })}
        onHeartbeat={vi.fn()}
        onRotateToken={() => "tok-rotated"}
        onRevoke={vi.fn()}
      />
    );

    const dialog = screen.getByRole("dialog", { name: /Manage Authorized Deployment Targets/i });
    expect(dialog).toHaveAttribute("aria-modal", "true");

    // Verify form inputs have accessible labels via htmlFor/id
    expect(screen.getByLabelText(/Target Label/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Mode \(Locked\)/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Allowed Domains/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Allowed Ports/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Allowed Config Paths/i)).toBeInTheDocument();

    // Status is readable as text (not color-only)
    expect(screen.getByTestId("target-status-tgt-prod-1")).toHaveTextContent("active");

    // Keyboard Close button focus and Escape-to-close
    const closeBtn = screen.getByRole("button", { name: /^Close$/i });
    closeBtn.focus();
    expect(document.activeElement).toBe(closeBtn);

    fireEvent.keyDown(window, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);

    // Responsive overflow safety on modal container
    const modalSurface = dialog.firstElementChild as HTMLElement;
    expect(modalSurface.style.maxHeight).toBe("90vh");
    expect(modalSurface.style.overflowY).toBe("auto");
  });

  it("exposes accessible radios, labels, checkbox, alerts, and submit button in ApprovalPanel", () => {
    render(
      <ApprovalPanel
        candidate={{
          runId: "run-u02",
          attempt: 1,
          currentAttempt: 1,
          baseSha: "abc1234",
          artifactDigest: "sha256:deadbeef",
          schemaVersion: CONTRACT_SCHEMA_VERSION,
          isLegacy: false,
          targetRequired: false,
          targetActive: false,
          hasRequiredProof: false,
          reviewVerdict: "approved",
        }}
        onSubmitIntent={vi.fn(async () => ({ status: "accepted" as const }))}
        onRefresh={vi.fn()}
      />
    );

    expect(screen.getByRole("region", { name: /Bound Delivery Approval/i })).toBeInTheDocument();

    const radios = screen.getAllByRole("radio");
    expect(radios.length).toBe(4);
    expect(screen.getByRole("radio", { name: /Create Pull Request/i })).not.toBeChecked();
    expect(screen.getByRole("radio", { name: /Push Branch Only/i })).not.toBeChecked();
    expect(screen.getByRole("radio", { name: /Keep Local Patch/i })).toBeChecked();
    expect(screen.getByRole("radio", { name: /Discard Patch/i })).not.toBeChecked();

    expect(screen.getByRole("checkbox", { name: /I manually confirm/i })).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent(/Actions restricted:/i);

    const submitBtn = screen.getByRole("button", { name: /Confirm Keep Local Patch/i });
    expect(submitBtn).toBeDisabled();

    fireEvent.click(screen.getByRole("radio", { name: /Create Pull Request/i }));
    expect(screen.getByLabelText(/Target Branch Name/i)).toBeInTheDocument();
  });

  it("renders readable text statuses, live regions, and wrapping layout in PipelineStatus", () => {
    let stream = createInitialStreamState("run-a11y");
    stream = applyPipelineEvent(
      stream,
      makeEvent({ seq: 1, agent_id: "repo_analyzer", agent_status: "completed", summary_redacted: "Done" })
    );
    stream = applyPipelineEvent(
      stream,
      makeEvent({ seq: 3, agent_id: "scanner", agent_status: "failed", summary_redacted: "Timeout" })
    );

    render(<PipelineStatus stream={stream} onReconcile={vi.fn()} />);

    const region = screen.getByRole("region", { name: /Live Pipeline Status/i });
    expect(region).toBeInTheDocument();

    // Gap warning uses role="alert"
    expect(screen.getByRole("alert")).toHaveTextContent(/Sequence gap detected/i);
    expect(screen.getByRole("button", { name: /Reconcile Now/i })).toBeInTheDocument();

    // No color-only status: every one of the 7 agents has explicit text status
    for (const id of ALL_AGENTS) {
      expect(screen.getByTestId(`agent-status-${id}`).textContent?.trim().length).toBeGreaterThan(0);
    }
    expect(screen.getByTestId("agent-status-repo_analyzer")).toHaveTextContent("completed");
    expect(screen.getByTestId("agent-status-scanner")).toHaveTextContent("failed");
    expect(screen.getByTestId("agent-status-inspector")).toHaveTextContent("unvisited");

    // Responsive wrap safety on header
    const header = region.querySelector("header") as HTMLElement;
    expect(header.style.flexWrap).toBe("wrap");
  });

  it("exposes accessible labels, status banner, and wrap safety in TargetSelector", () => {
    render(
      <TargetSelector
        repoUrl="https://github.com/org/repo"
        refName="main"
        targets={[SAMPLE_TARGET]}
        selectedTargetId={null}
        onSelectTarget={vi.fn()}
        isGuest
        isDemo={false}
        onOpenManager={vi.fn()}
        onLaunch={vi.fn()}
      />
    );

    expect(screen.getByRole("region", { name: /Run Target Selection/i })).toBeInTheDocument();
    expect(screen.getByLabelText(/Authorized Deployment Target/i)).toBeDisabled();
    expect(screen.getByRole("status")).toHaveTextContent(/Guest sessions cannot enroll or select/i);
    expect(screen.getByRole("button", { name: /Preview Launch Payload/i })).toBeInTheDocument();

    const pre = screen.getByTestId("launch-payload-preview");
    expect(pre.style.whiteSpace).toBe("pre-wrap");
  });
});
