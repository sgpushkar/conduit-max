import "@testing-library/jest-dom/vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Repo, Run } from "../lib/api";

const mockMe = vi.fn();
const mockAuthConfig = vi.fn();
const mockListRuns = vi.fn();
const mockGetRun = vi.fn();
const mockSubscribeRunEvents = vi.fn();
const mockRepos = vi.fn();

vi.mock("../lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/api")>();
  return {
    ...actual,
    me: (...args: unknown[]) => mockMe(...args),
    authConfig: (...args: unknown[]) => mockAuthConfig(...args),
    listRuns: (...args: unknown[]) => mockListRuns(...args),
    getRun: (...args: unknown[]) => mockGetRun(...args),
    subscribeRunEvents: (...args: unknown[]) => mockSubscribeRunEvents(...args),
    repos: (...args: unknown[]) => mockRepos(...args),
  };
});

import App from "../App";
import RepoExplorerModal from "../components/RepoExplorerModal";

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function makeRun(overrides: Partial<Run> = {}): Run {
  return {
    id: "run-f4-1234",
    repo_url: "https://github.com/sgpushkar/Vulnerability-repo_test",
    base_sha: "a".repeat(40),
    attempts: 1,
    files: ["app.js"],
    local_path: null,
    demo: false,
    policy: { auto_pr: false, actions: [] },
    state: "scanning",
    verified: false,
    error: "",
    pr_url: null,
    history: [{ state: "scanning", at: "2026-12-05T10:00:00Z", note: "" }],
    scan: { status: "ok", note: "", findings: [] },
    patch: null,
    review: null,
    tests: null,
    ...overrides,
  };
}

describe("F3, F4, and F12 UI fixes", () => {
  it("renders distinct sibling keys and fetches local_path once when transitioning to awaiting_approval", async () => {
    const scanningRun = makeRun({ state: "scanning", local_path: null });
    const approvalRunWithNullPath = makeRun({ state: "awaiting_approval", local_path: null });
    const hydratedApprovalRun = makeRun({
      state: "awaiting_approval",
      local_path: "/tmp/conduit-ws-123",
      verified: true,
      artifact_digest: "b".repeat(64),
    });

    let streamOnRun: ((run: Run) => void) | undefined;
    mockMe.mockResolvedValue({ login: "analyst", user_id: "u1", demo: false, has_token: false, csrf: "c" });
    mockAuthConfig.mockResolvedValue({
      github_configured: false,
      pat_supported: true,
      direct_scan: true,
      auto_publish: false,
      server_token_configured: false,
    });
    mockListRuns.mockResolvedValue([scanningRun]);
    mockGetRun.mockResolvedValue(hydratedApprovalRun);
    mockSubscribeRunEvents.mockImplementation((_id: string, onRun: (r: Run) => void) => {
      streamOnRun = onRun;
      return () => {};
    });

    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        if (String(url).includes("/api/runtime")) {
          return new Response(JSON.stringify({ worker: "ok", queue: "ok", database: "ok", sandbox: "ok" }), { status: 200 });
        }
        if (String(url).includes("/api/me")) {
          return new Response(JSON.stringify({ user_id: "u1" }), { status: 200 });
        }
        return new Response(JSON.stringify({}), { status: 200 });
      })
    );

    const errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});

    render(<App />);

    const historyRow = await screen.findByText("sgpushkar/Vulnerability-repo_test");
    fireEvent.click(historyRow);

    await waitFor(() => expect(mockSubscribeRunEvents).toHaveBeenCalledTimes(1));

    const duplicateKeyCalls = errorSpy.mock.calls.filter((args) =>
      String(args[0]).includes("same key")
    );
    expect(duplicateKeyCalls).toHaveLength(0);

    act(() => {
      streamOnRun?.(approvalRunWithNullPath);
    });

    fireEvent.click(await screen.findByRole("button", { name: "Create pull request" }));
    expect(await screen.findByText("/tmp/conduit-ws-123")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Copy Path/i })).toBeInTheDocument();
    expect(mockGetRun).toHaveBeenCalledWith("run-f4-1234");
  });

  it("fetches once on open and ignores stale search responses in RepoExplorerModal", async () => {
    let resolveSlow!: (rows: Repo[]) => void;
    const slowPromise = new Promise<Repo[]>((resolve) => {
      resolveSlow = resolve;
    });

    const makeRepo = (full_name: string): Repo => ({
      full_name,
      html_url: `https://github.com/${full_name}`,
      description: null,
      language: "TypeScript",
      default_branch: "main",
      private: false,
      updated_at: null,
      source: "github",
    });

    mockRepos.mockImplementation((q: string) => {
      if (q === "old") return slowPromise;
      if (q === "new") return Promise.resolve([makeRepo("org/new-repo")]);
      return Promise.resolve([makeRepo("org/initial-repo")]);
    });

    render(
      <RepoExplorerModal
        isOpen={true}
        onClose={vi.fn()}
        onSelectRepo={vi.fn()}
        user={null}
      />
    );

    expect(await screen.findByText("org/initial-repo")).toBeInTheDocument();
    expect(mockRepos).toHaveBeenCalledTimes(1);

    const input = screen.getByPlaceholderText(/Search repositories by name/i);
    fireEvent.change(input, { target: { value: "old" } });
    await waitFor(() => expect(mockRepos).toHaveBeenCalledWith("old"), { timeout: 1000 });

    fireEvent.change(input, { target: { value: "new" } });
    expect(await screen.findByText("org/new-repo", {}, { timeout: 1000 })).toBeInTheDocument();

    await act(async () => {
      resolveSlow([makeRepo("org/old-repo")]);
    });

    expect(screen.getByText("org/new-repo")).toBeInTheDocument();
    expect(screen.queryByText("org/old-repo")).not.toBeInTheDocument();
  });
});
