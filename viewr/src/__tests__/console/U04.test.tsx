import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import s01Fixture from "../../fixtures/s01_targets.json";
import TargetManagerModal from "../../console/TargetManagerModal";
import TargetSelector, {
  buildRunLaunchPayload,
  DeploymentTarget,
} from "../../console/TargetSelector";

afterEach(() => {
  cleanup();
});

const targets = s01Fixture as unknown as DeploymentTarget[];

describe("U04 authorized target UI", () => {
  it("C1: defaults to code-only and sends no target_id property", () => {
    const { payload } = buildRunLaunchPayload({
      repoUrl: "https://github.com/example/repo-a",
      ref: "main",
      selectedTargetId: null,
      targets,
      isGuest: false,
      isDemo: false,
    });

    expect(payload).toEqual({
      repo_url: "https://github.com/example/repo-a",
      ref: "main",
      auto_pr: false,
    });
    expect("target_id" in payload).toBe(false);
  });

  it("shows how old a server check is, what it missed, and why another cannot be used", () => {
    const base = { ...targets[0], status: "active" as const, last_heartbeat_at: "2026-12-23T10:00:00Z" };
    render(
      <TargetSelector
        repoUrl="https://github.com/example/repo-a"
        refName="main"
        targets={[
          { ...base, target_id: "vps", label: "vps", gaps: ["firewall rules"] },
          { ...base, target_id: "old", label: "old: too old, run it again", status: "offline" },
        ]}
        selectedTargetId="vps"
        onSelectTarget={vi.fn()}
        isGuest={false}
        isDemo={false}
      />
    );
    expect(screen.getByText(/Checked .*2026.*Not available: firewall rules/)).toBeInTheDocument();
    expect(screen.getByText("old: too old, run it again")).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: /old/ })).toBeNull();
  });

  it("blocks guest and demo users from selecting targets", () => {
    const onSelect = vi.fn();
    const { rerender } = render(
      <TargetSelector
        repoUrl="https://github.com/example/repo-a"
        refName="main"
        targets={targets}
        selectedTargetId={null}
        onSelectTarget={onSelect}
        isGuest={true}
        isDemo={false}
      />
    );

    expect(screen.getByTestId("target-blocked-banner")).toHaveTextContent(/Guest/);
    expect(screen.getByLabelText(/Server to check/i)).toBeDisabled();

    rerender(
      <TargetSelector
        repoUrl="https://github.com/example/repo-a"
        refName="main"
        targets={targets}
        selectedTargetId={null}
        onSelectTarget={onSelect}
        isGuest={false}
        isDemo={true}
      />
    );
    expect(screen.getByTestId("target-blocked-banner")).toHaveTextContent(/Demo/);
    expect(screen.getByLabelText(/Server to check/i)).toBeDisabled();

    const guestAttempt = buildRunLaunchPayload({
      repoUrl: "https://github.com/example/repo-a",
      ref: "main",
      selectedTargetId: "target-a",
      targets,
      isGuest: true,
      isDemo: false,
    });
    expect("target_id" in guestAttempt.payload).toBe(false);
  });

  it("invalidates pending selection when the target is revoked", () => {
    const onSelect = vi.fn();
    const revokedTargets = targets.map((t) =>
      t.target_id === "target-a" ? { ...t, status: "revoked" as const } : t
    );

    render(
      <TargetSelector
        repoUrl="https://github.com/example/repo-a"
        refName="main"
        targets={revokedTargets}
        selectedTargetId="target-a"
        onSelectTarget={onSelect}
        onLaunch={vi.fn()}
        isGuest={false}
        isDemo={false}
      />
    );

    expect(onSelect).toHaveBeenCalledWith(null);
    expect(screen.getByTestId("target-revoked-banner")).toBeInTheDocument();
    expect(screen.getByTestId("launch-payload-preview")).not.toHaveTextContent("target_id");
  });

  it("supports owner enrollment (read_only locked), one-use setup token, heartbeat, rotation, and revocation", () => {
    const onRegister = vi.fn().mockReturnValue({
      target: {
        target_id: "target-new",
        label: "new-node",
        mode: "read_only",
        status: "pending_setup",
        allowed_domains: ["new.example.internal"],
        allowed_ports: [443],
        allowed_config_paths: ["/etc/nginx/sites-enabled"],
        last_heartbeat_at: null,
        policy_revision: 1,
        token_generation: 1,
      },
      oneUseSetupToken: "oneuse-mock-setup-001",
    });
    const onHeartbeat = vi.fn();
    const onRotate = vi.fn().mockReturnValue("rotated-mock-token-002");
    const onRevoke = vi.fn();

    render(
      <TargetManagerModal
        isOpen={true}
        onClose={vi.fn()}
        targets={targets}
        isOwner={true}
        onRegister={onRegister}
        onHeartbeat={onHeartbeat}
        onRotateToken={onRotate}
        onRevoke={onRevoke}
      />
    );

    expect(screen.getByLabelText(/Mode \(Locked\)/i)).toHaveValue("read_only");
    expect(screen.getByLabelText(/Mode \(Locked\)/i)).toBeDisabled();

    fireEvent.change(screen.getByLabelText(/Target Label/i), { target: { value: "new-node" } });
    fireEvent.click(screen.getByRole("button", { name: /Register & Generate One-Use Setup Token/i }));
    expect(onRegister).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId("ephemeral-setup-token")).toHaveTextContent("oneuse-mock-setup-001");

    fireEvent.click(screen.getAllByRole("button", { name: "Heartbeat" })[0]);
    expect(onHeartbeat).toHaveBeenCalledWith("target-a");

    fireEvent.click(screen.getAllByRole("button", { name: "Rotate Token" })[0]);
    expect(onRotate).toHaveBeenCalledWith("target-a");
    expect(screen.getByTestId("ephemeral-setup-token")).toHaveTextContent("rotated-mock-token-002");

    fireEvent.click(screen.getAllByRole("button", { name: "Revoke" })[0]);
    expect(onRevoke).toHaveBeenCalledWith("target-a");
  });
});
