import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import RunReports from "../components/RunReports";
import { approve, Run } from "../lib/api";
import report from "../../../sukant/fixtures/report.json";

const run = {id: "run-a", base_sha: "a".repeat(40), attempts: 2, artifact_digest: "b".repeat(64)} as Run;
const respond = (value: unknown) => new Response(JSON.stringify(value), {status: 200});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

it("loads the selected report and blocks export after account change", async () => {
  let owner = "123";
  const request = vi.fn(async (url: string) => {
    if (url.endsWith("/api/me")) return respond({user_id: owner, csrf: "csrf"});
    if (url.endsWith("/api/runs/run-a/report?version=1.0.0")) return respond(report);
    throw new Error("Unexpected endpoint");
  });
  vi.stubGlobal("fetch", request);
  render(<RunReports run={run} owner={owner} />);
  fireEvent.click(screen.getByText("View security reports"));
  await screen.findByLabelText("Reports and exports");
  owner = "other";
  fireEvent.click(screen.getByText("Export JSON"));
  expect(await screen.findByRole("alert")).toHaveTextContent("session or report changed");
});

it("binds approval to the exact attempt on screen", async () => {
  const request = vi.fn(async (_url: string, _init: RequestInit) => respond({}));
  vi.stubGlobal("fetch", request);
  await approve(run.id, "local", undefined, undefined, undefined, run);
  expect(JSON.parse(String(request.mock.calls[0][1].body))).toEqual({
    action: "local", confirm: true, commit_sha: run.base_sha,
    attempt: 2, diff_hash: run.artifact_digest,
  });
});

it("never replays a denied approval or switches to a guest", async () => {
  const request = vi.fn(async () => new Response(JSON.stringify({detail:"Denied"}), {status:403}));
  vi.stubGlobal("fetch", request);
  await expect(approve(run.id,"pr","conduit/test",undefined,undefined,run)).rejects.toThrow("Denied");
  expect(request).toHaveBeenCalledTimes(1);
});
