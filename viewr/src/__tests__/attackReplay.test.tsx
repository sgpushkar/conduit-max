import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import AttackReplay from "../components/AttackReplay";
import type { AttackReport } from "../lib/api";

afterEach(cleanup);

describe("AttackReplay", () => {
  it("shows both Breached and Blocked when an attack is breached before and blocked after", () => {
    const report: AttackReport = {
      status: "ok",
      note: "",
      attacks: [
        {
          title: "SQL injection in user lookup",
          kind: "sqli",
          file: "server/users.js",
          line: 18,
          payload: "' OR '1'='1",
          before: { normal: "works", attack: "breached", observed: "Returned 5 rows" },
          after: { normal: "works", attack: "blocked", observed: "Returned 400" },
        },
      ],
    };

    render(<AttackReplay report={report} />);

    expect(screen.getByRole("heading", { name: "Attack replay" })).toBeInTheDocument();
    expect(screen.getByText("CONDUIT ran the same attack on the original code and on the fix.")).toBeInTheDocument();
    expect(screen.getByText("SQL injection in user lookup")).toBeInTheDocument();
    expect(screen.getByText("server/users.js:18")).toBeInTheDocument();
    expect(screen.getByText("Attack input")).toBeInTheDocument();
    expect(screen.getByText("' OR '1'='1")).toBeInTheDocument();
    expect(screen.getByText("Breached")).toBeInTheDocument();
    expect(screen.getByText("Blocked")).toBeInTheDocument();
    expect(screen.getAllByText("Works")).toHaveLength(2);
    expect(screen.getByRole("table")).toBeInTheDocument();
  });

  it("shows Not run yet in both after cells when after is null", () => {
    const report: AttackReport = {
      status: "ok",
      note: "",
      attacks: [
        {
          title: "Path traversal",
          kind: "path-traversal",
          file: "server/files.js",
          line: 24,
          payload: "../../etc/passwd",
          before: { normal: "works", attack: "breached", observed: "Leaked file" },
          after: null,
        },
      ],
    };

    render(<AttackReplay report={report} />);

    expect(screen.getByText("Breached")).toBeInTheDocument();
    expect(screen.getAllByText("Not run yet")).toHaveLength(2);
  });

  it("shows Could not confirm and never Blocked when attack outcome is unknown", () => {
    const report: AttackReport = {
      status: "ok",
      note: "",
      attacks: [
        {
          title: "Command injection",
          kind: "cmdi",
          file: "server/run.js",
          line: 9,
          payload: "",
          before: { normal: "works", attack: "breached", observed: "Executed id" },
          after: { normal: "broken", attack: "unknown", observed: "Process timed out" },
        },
      ],
    };

    render(<AttackReplay report={report} />);

    expect(screen.getByText("Could not confirm")).toBeInTheDocument();
    expect(screen.queryByText("Blocked")).not.toBeInTheDocument();
    expect(screen.getByText("Broken")).toBeInTheDocument();
    expect(screen.queryByText("Attack input")).not.toBeInTheDocument();
  });

  it("shows only the note and no table when attacks is empty", () => {
    const report: AttackReport = {
      status: "unavailable",
      note: "No finding broke the original code during replay.",
      attacks: [],
    };

    render(<AttackReplay report={report} />);

    expect(screen.getByRole("heading", { name: "Attack replay" })).toBeInTheDocument();
    expect(screen.getByText("No finding broke the original code during replay.")).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });
});
