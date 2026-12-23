import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import App from "../App";
import { session } from "../lib/api";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const guest = { login: "Workspace Analyst", user_id: "g1", demo: false, has_token: false, csrf: "c" };
let signedIn = false;
let calls: string[] = [];

function serve(overrides: Record<string, () => Response> = {}) {
  vi.stubGlobal("fetch", vi.fn(async (input: string) => {
    const path = new URL(input, "http://localhost:8000").pathname;
    calls.push(path);
    if (overrides[path]) return overrides[path]();
    if (path === "/api/me") return signedIn ? json(guest) : json({ detail: "Sign in required" }, 401);
    if (path === "/auth/guest") { signedIn = true; return json(guest); }
    if (path === "/auth/logout") { signedIn = false; return json({ ok: true }); }
    if (path === "/api/auth-config") return json({ github_configured: true, pat_supported: true, direct_scan: true });
    return json([]);
  }));
}

beforeEach(() => {
  signedIn = false;
  calls = [];
  session.logout();
  window.history.replaceState({}, "", "/");
  serve();
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

it("shows signed-out visitors the landing page without creating a guest session", async () => {
  render(<App />);
  expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent("Find the flaw.");
  expect(calls).not.toContain("/auth/guest");
});

it("opens the login page, starts a guest session, and returns to the landing page on leaving", async () => {
  render(<App />);
  await screen.findByRole("heading", { level: 1 });
  window.location.hash = "sign-in";
  expect(await screen.findByRole("heading", { name: "Sign in to CONDUIT" })).toBeInTheDocument();
  expect(await screen.findByRole("link", { name: "Continue with GitHub" }))
    .toHaveAttribute("href", expect.stringMatching(/\/auth\/github\/login$/));
  fireEvent.click(screen.getByRole("button", { name: "Try the sample repository" }));
  fireEvent.click(await screen.findByRole("button", { name: "Leave guest session" }));
  expect(await screen.findByText(/Find the flaw/)).toBeInTheDocument();
});

it("keeps the visitor on the form with the reason when a token is refused", async () => {
  serve({ "/auth/token": () => json({ detail: "Invalid GitHub token or missing permissions" }, 401) });
  window.history.replaceState({}, "", "/#sign-in");
  render(<App />);
  fireEvent.change(await screen.findByLabelText("Personal access token"), { target: { value: "bad" } });
  fireEvent.click(screen.getByText("Sign in with token"));
  await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Invalid GitHub token"));
});

it("explains a cancelled GitHub sign-in on the login page", async () => {
  window.history.replaceState({}, "", "/?auth_error=access_denied");
  render(<App />);
  expect(await screen.findByRole("alert")).toHaveTextContent("cancelled");
  expect(window.location.search).toBe("");
});

it("shows the typed name inside the unsafe query and apart from the patched one", async () => {
  render(<App />);
  const input = await screen.findByLabelText("Name");
  expect(screen.getByText(/every user is returned/)).toBeInTheDocument();
  fireEvent.change(input, { target: { value: "ann" } });
  expect(screen.getByTestId("unsafe-query")).toHaveTextContent("SELECT * FROM users WHERE name = 'ann'");
  expect(screen.getByTestId("safe-value")).toHaveTextContent("ann");
  expect(screen.getByText(/This name is harmless/)).toBeInTheDocument();
});
