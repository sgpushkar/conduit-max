import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import EvaluationDashboard from "../../console/EvaluationDashboard";
import { calculateEvaluationMetrics, EvaluationDataset } from "../../console/metrics";
import outcomesFixture from "../../fixtures/outcomes.json";

afterEach(() => {
  cleanup();
});

const mixedDataset = outcomesFixture.datasets.mixed as EvaluationDataset;
const falselyVerifiedDataset = outcomesFixture.datasets.falsely_verified as EvaluationDataset;
const emptyDataset = outcomesFixture.datasets.empty as EvaluationDataset;

describe("U08 evaluation dashboard and metrics", () => {
  it("separates unmeasured operations from failed attempts", () => {
    const baseline = calculateEvaluationMetrics(mixedDataset);
    expect(baseline.recoverySuccess.status).toBe("unavailable");
    const measured = calculateEvaluationMetrics({...mixedDataset, cases: [
      {...mixedDataset.cases[0], workflow_completed: true, recovery_succeeded: true,
        remediation_accepted: false, verification_succeeded: true},
      {...mixedDataset.cases[1], workflow_completed: false, recovery_succeeded: false,
        remediation_accepted: null, verification_succeeded: false},
      mixedDataset.cases[2],
    ]});
    expect(measured.workflowCompletion).toMatchObject({numerator: 1, denominator: 2});
    expect(measured.recoverySuccess).toMatchObject({numerator: 1, denominator: 2});
    expect(measured.verificationSuccess).toMatchObject({numerator: 1, denominator: 2});
    expect(measured.remediationAcceptance).toMatchObject({numerator: 0, denominator: 1});
  });
  it("computes exact hand-calculated metrics for the mixed fixture", () => {
    const m = calculateEvaluationMetrics(mixedDataset);

    expect(m.totalCases).toBe(8);
    expect(m.tp).toBe(3);
    expect(m.fp).toBe(1);
    expect(m.tn).toBe(3);
    expect(m.fn).toBe(1);

    expect(m.precision).toEqual({ status: "ok", value: 0.75, numerator: 3, denominator: 4 });
    expect(m.recall).toEqual({ status: "ok", value: 0.75, numerator: 3, denominator: 4 });
    expect(m.falsePositiveRate).toEqual({ status: "ok", value: 0.25, numerator: 1, denominator: 4 });
    expect(m.verificationShare).toEqual({ status: "ok", value: 0.5, numerator: 2, denominator: 4 });
    expect(m.falseVerifications).toEqual({ status: "ok", value: 0, numerator: 0, denominator: 2 });
    expect(m.regressions).toEqual({ status: "ok", value: 0.25, numerator: 1, denominator: 4 });
    expect(m.unsupportedCoverage).toEqual({
      status: "ok",
      value: 0.125,
      numerator: 1,
      denominator: 8,
    });
    expect(m.avgAttemptsPerFinding).toEqual({
      status: "ok",
      value: 1.75,
      numerator: 7,
      denominator: 4,
    });
    expect(m.avgDurationMsPerFinding).toEqual({
      status: "ok",
      value: 20000,
      numerator: 80000,
      denominator: 4,
    });

    expect(m.gateStatus).toBe("passed");
    expect(m.gatePassed).toBe(true);
  });

  it("renders numerator/denominator ratios and PASSED banner for mixed fixture", () => {
    render(<EvaluationDashboard dataset={mixedDataset} />);

    expect(screen.getByRole("region", { name: "Evaluation Dashboard" })).toBeInTheDocument();
    expect(screen.getByText(/separate from live run execution/i)).toBeInTheDocument();

    expect(screen.getByTestId("eval-gate-banner")).toHaveTextContent("PASSED");
    expect(screen.getByTestId("eval-total-cases")).toHaveTextContent("8");
    expect(screen.getByTestId("eval-tp")).toHaveTextContent("3");
    expect(screen.getByTestId("eval-fp")).toHaveTextContent("1");
    expect(screen.getByTestId("eval-tn")).toHaveTextContent("3");
    expect(screen.getByTestId("eval-fn")).toHaveTextContent("1");

    expect(screen.getByTestId("eval-precision")).toHaveTextContent("3 / 4 (75.0%)");
    expect(screen.getByTestId("eval-recall")).toHaveTextContent("3 / 4 (75.0%)");
    expect(screen.getByTestId("eval-fpr")).toHaveTextContent("1 / 4 (25.0%)");
    expect(screen.getByTestId("eval-verification-share")).toHaveTextContent("2 / 4 (50.0%)");
    expect(screen.getByTestId("eval-false-verifications")).toHaveTextContent("0 / 2 (0.0%)");
    expect(screen.getByTestId("eval-regressions")).toHaveTextContent("1 / 4 (25.0%)");
    expect(screen.getByTestId("eval-unsupported-coverage")).toHaveTextContent("1 / 8 (12.5%)");
    expect(screen.getByTestId("eval-avg-attempts")).toHaveTextContent("7 / 4 (1.75 attempts)");
    expect(screen.getByTestId("eval-avg-duration")).toHaveTextContent("80000 / 4 (20000 ms)");
  });

  it("returns and renders unavailable for every empty-denominator metric and fails gate on empty fixture", () => {
    const m = calculateEvaluationMetrics(emptyDataset);

    expect(m.totalCases).toBe(0);
    expect(m.gatePassed).toBe(false);
    expect(m.gateStatus).toBe("unavailable");

    const ratioFields = [
      m.precision,
      m.recall,
      m.falsePositiveRate,
      m.verificationShare,
      m.falseVerifications,
      m.regressions,
      m.unsupportedCoverage,
      m.avgAttemptsPerFinding,
      m.avgDurationMsPerFinding,
    ];
    for (const metric of ratioFields) {
      expect(metric.status).toBe("unavailable");
      expect(metric.numerator).toBe(0);
      expect(metric.denominator).toBe(0);
    }

    render(<EvaluationDashboard dataset={emptyDataset} />);

    const banner = screen.getByTestId("eval-gate-banner");
    expect(banner).toHaveTextContent("UNAVAILABLE — EMPTY DATASET");
    expect(banner.textContent?.toLowerCase()).not.toContain("passed");

    const metricTestIds = [
      "eval-precision",
      "eval-recall",
      "eval-fpr",
      "eval-verification-share",
      "eval-false-verifications",
      "eval-regressions",
      "eval-unsupported-coverage",
      "eval-avg-attempts",
      "eval-avg-duration",
    ];
    for (const id of metricTestIds) {
      const el = screen.getByTestId(id);
      expect(el).toHaveTextContent(/^unavailable$/);
      expect(el.textContent).not.toContain("NaN");
      expect(el.textContent).not.toContain("0");
    }
  });

  it("fails the evaluation gate when a negative case is falsely marked fixed_verified despite high precision/recall", () => {
    const m = calculateEvaluationMetrics(falselyVerifiedDataset);

    expect(m.tp).toBe(3);
    expect(m.fp).toBe(1);
    expect(m.tn).toBe(1);
    expect(m.fn).toBe(0);
    expect(m.precision).toEqual({ status: "ok", value: 0.75, numerator: 3, denominator: 4 });
    expect(m.recall).toEqual({ status: "ok", value: 1, numerator: 3, denominator: 3 });
    expect(m.falseVerifications).toEqual({ status: "ok", value: 0.25, numerator: 1, denominator: 4 });
    expect(m.gateStatus).toBe("failed");
    expect(m.gatePassed).toBe(false);

    render(<EvaluationDashboard dataset={falselyVerifiedDataset} />);

    const banner = screen.getByTestId("eval-gate-banner");
    expect(banner).toHaveTextContent("FAILED — FALSE VERIFICATION DETECTED");
    expect(screen.getByTestId("eval-precision")).toHaveTextContent("3 / 4 (75.0%)");
    expect(screen.getByTestId("eval-recall")).toHaveTextContent("3 / 3 (100.0%)");
    expect(screen.getByTestId("eval-false-verifications")).toHaveTextContent("1 / 4 (25.0%)");
  });

  it("does not invent zeros for missing attempts/duration on flagged findings", () => {
    const partialTelemetry: EvaluationDataset = {
      id: "partial-telemetry",
      name: "Partial Telemetry",
      description: "Flagged finding with missing attempt and duration telemetry.",
      schema_version: "1.0.0",
      label_sources: ["Y08"],
      synthetic: true,
      cases: [
        {
          id: "pt-01",
          source_label: "Y08",
          layer: "code",
          adjudicated_label: "positive",
          system_flagged: true,
          reported_outcome: "unresolved",
          regression: false,
          unsupported_coverage: false,
          attempts: null,
          duration_ms: null,
          notes: "Telemetry missing.",
        },
      ],
    };

    const m = calculateEvaluationMetrics(partialTelemetry);
    expect(m.precision).toEqual({ status: "ok", value: 1, numerator: 1, denominator: 1 });
    expect(m.avgAttemptsPerFinding.status).toBe("unavailable");
    expect(m.avgDurationMsPerFinding.status).toBe("unavailable");
    expect(m.falseVerifications.status).toBe("unavailable");
  });

  it("supports accessible dataset switching when selector props are supplied", () => {
    const onSelect = vi.fn();
    render(
      <EvaluationDashboard
        dataset={mixedDataset}
        datasets={[mixedDataset, falselyVerifiedDataset, emptyDataset]}
        onSelectDataset={onSelect}
      />
    );

    const select = screen.getByLabelText("Dataset");
    expect(select).toHaveValue("mixed");
    fireEvent.change(select, { target: { value: "falsely_verified" } });
    expect(onSelect).toHaveBeenCalledWith("falsely_verified");
  });
});
