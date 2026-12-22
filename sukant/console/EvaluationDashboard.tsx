import React from "react";
import {
  calculateEvaluationMetrics,
  EvaluationDataset,
  formatRatioMean,
  formatRatioPercent,
  RatioMetric,
} from "./metrics";

export interface EvaluationDashboardProps {
  dataset: EvaluationDataset;
  datasets?: EvaluationDataset[];
  onSelectDataset?: (datasetId: string) => void;
}

const GATE_BANNER_STYLE = {
  passed: {
    bg: "#064e3b",
    borderColor: "#10b981",
    color: "#ecfdf5",
    label: "PASSED",
  },
  failed: {
    bg: "#7f1d1d",
    borderColor: "#ef4444",
    color: "#fef2f2",
    label: "FAILED — FALSE VERIFICATION DETECTED",
  },
  unavailable: {
    bg: "#1e293b",
    borderColor: "#64748b",
    color: "#e2e8f0",
    label: "UNAVAILABLE — EMPTY DATASET",
  },
} as const;

interface MetricCardProps {
  testId: string;
  label: string;
  metric: RatioMetric;
  displayValue: string;
  formula: string;
}

function MetricCard({ testId, label, metric, displayValue, formula }: MetricCardProps) {
  return (
    <div
      style={{
        background: "#020617",
        borderStyle: "solid",
        borderWidth: 1,
        borderColor: metric.status === "unavailable" ? "#334155" : "#475569",
        borderRadius: 8,
        padding: 12,
        display: "flex",
        flexDirection: "column",
        gap: 4,
      }}
    >
      <div style={{ fontSize: 12, color: "#94a3b8" }}>{label}</div>
      <div
        data-testid={testId}
        style={{
          fontSize: 16,
          fontWeight: 600,
          color: metric.status === "unavailable" ? "#94a3b8" : "#e2e8f0",
        }}
      >
        {displayValue}
      </div>
      <div style={{ fontSize: 11, color: "#64748b" }}>
        {metric.status === "unavailable" ? metric.reason : formula}
      </div>
    </div>
  );
}

export default function EvaluationDashboard({
  dataset,
  datasets,
  onSelectDataset,
}: EvaluationDashboardProps) {
  const metrics = calculateEvaluationMetrics(dataset);
  const banner = GATE_BANNER_STYLE[metrics.gateStatus];

  return (
    <section
      aria-label="Evaluation Dashboard"
      style={{
        borderStyle: "solid",
        borderWidth: 1,
        borderColor: "#334155",
        borderRadius: 10,
        padding: 16,
        background: "#0f172a",
        color: "#e2e8f0",
        display: "flex",
        flexDirection: "column",
        gap: 14,
      }}
    >
      <header
        style={{
          display: "flex",
          flexWrap: "wrap",
          justifyContent: "space-between",
          alignItems: "flex-start",
          gap: 12,
        }}
      >
        <div>
          <h3 style={{ margin: 0, fontSize: 16 }}>Evaluation Dashboard (Offline Adjudication)</h3>
          <p style={{ margin: "4px 0 0", fontSize: 12, color: "#94a3b8" }}>
            Independent benchmark metrics — separate from live run execution. Sources:{" "}
            <code>{dataset.label_sources.join(", ")}</code>
            {dataset.synthetic ? " · Synthetic fixture" : ""}
            {" · "}Cases: <strong data-testid="eval-total-cases">{metrics.totalCases}</strong>
          </p>
        </div>

        {datasets && datasets.length > 0 && onSelectDataset && (
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <label htmlFor="eval-dataset-select" style={{ fontSize: 12, color: "#94a3b8" }}>
              Dataset
            </label>
            <select
              id="eval-dataset-select"
              name="eval-dataset"
              value={dataset.id}
              onChange={(e) => onSelectDataset(e.target.value)}
              style={{
                background: "#020617",
                color: "#e2e8f0",
                borderStyle: "solid",
                borderWidth: 1,
                borderColor: "#334155",
                borderRadius: 6,
                padding: "5px 8px",
                fontSize: 12,
              }}
            >
              {datasets.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name} ({d.cases.length})
                </option>
              ))}
            </select>
          </div>
        )}
      </header>

      <div
        role="status"
        aria-live="polite"
        data-testid="eval-gate-banner"
        style={{
          background: banner.bg,
          borderStyle: "solid",
          borderWidth: 1,
          borderColor: banner.borderColor,
          color: banner.color,
          borderRadius: 8,
          padding: "10px 12px",
          display: "flex",
          flexDirection: "column",
          gap: 2,
        }}
      >
        <strong style={{ fontSize: 13 }}>{banner.label}</strong>
        <span style={{ fontSize: 12 }}>{metrics.gateReason}</span>
      </div>

      <div>
        <h4 style={{ margin: "0 0 8px", fontSize: 13, color: "#cbd5e1" }}>Confusion Matrix</h4>
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(120px, 1fr))",
            gap: 8,
          }}
        >
          <div
            style={{
              background: "#020617",
              borderStyle: "solid",
              borderWidth: 1,
              borderColor: "#334155",
              borderRadius: 8,
              padding: 10,
            }}
          >
            <div style={{ fontSize: 11, color: "#94a3b8" }}>True Positives (TP)</div>
            <div data-testid="eval-tp" style={{ fontSize: 18, fontWeight: 700 }}>
              {metrics.tp}
            </div>
          </div>
          <div
            style={{
              background: "#020617",
              borderStyle: "solid",
              borderWidth: 1,
              borderColor: "#334155",
              borderRadius: 8,
              padding: 10,
            }}
          >
            <div style={{ fontSize: 11, color: "#94a3b8" }}>False Positives (FP)</div>
            <div data-testid="eval-fp" style={{ fontSize: 18, fontWeight: 700 }}>
              {metrics.fp}
            </div>
          </div>
          <div
            style={{
              background: "#020617",
              borderStyle: "solid",
              borderWidth: 1,
              borderColor: "#334155",
              borderRadius: 8,
              padding: 10,
            }}
          >
            <div style={{ fontSize: 11, color: "#94a3b8" }}>True Negatives (TN)</div>
            <div data-testid="eval-tn" style={{ fontSize: 18, fontWeight: 700 }}>
              {metrics.tn}
            </div>
          </div>
          <div
            style={{
              background: "#020617",
              borderStyle: "solid",
              borderWidth: 1,
              borderColor: "#334155",
              borderRadius: 8,
              padding: 10,
            }}
          >
            <div style={{ fontSize: 11, color: "#94a3b8" }}>False Negatives (FN)</div>
            <div data-testid="eval-fn" style={{ fontSize: 18, fontWeight: 700 }}>
              {metrics.fn}
            </div>
          </div>
        </div>
      </div>

      <div>
        <h4 style={{ margin: "0 0 8px", fontSize: 13, color: "#cbd5e1" }}>
          Detection &amp; Remediation Metrics
        </h4>
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))",
            gap: 8,
          }}
        >
          <MetricCard
            testId="eval-precision"
            label="Precision"
            metric={metrics.precision}
            displayValue={formatRatioPercent(metrics.precision)}
            formula="TP / (TP + FP)"
          />
          <MetricCard
            testId="eval-recall"
            label="Recall"
            metric={metrics.recall}
            displayValue={formatRatioPercent(metrics.recall)}
            formula="TP / (TP + FN)"
          />
          <MetricCard
            testId="eval-fpr"
            label="False Positive Rate"
            metric={metrics.falsePositiveRate}
            displayValue={formatRatioPercent(metrics.falsePositiveRate)}
            formula="FP / (FP + TN)"
          />
          <MetricCard
            testId="eval-verification-share"
            label="Verification Share"
            metric={metrics.verificationShare}
            displayValue={formatRatioPercent(metrics.verificationShare)}
            formula="Verified fixes / flagged findings"
          />
            <MetricCard
              testId="eval-acceptance"
              label="Remediation Acceptance"
              metric={metrics.remediationAcceptance}
              displayValue={formatRatioPercent(metrics.remediationAcceptance)}
              formula="Accepted / recorded decisions"
            />
            <MetricCard
              testId="eval-verification-success"
              label="Verification Success"
              metric={metrics.verificationSuccess}
              displayValue={formatRatioPercent(metrics.verificationSuccess)}
              formula="Successful checks / recorded verification attempts"
            />
            <MetricCard
              testId="eval-completion"
              label="Workflow Completion"
              metric={metrics.workflowCompletion}
              displayValue={formatRatioPercent(metrics.workflowCompletion)}
              formula="Completed / recorded workflows"
            />
            <MetricCard
              testId="eval-recovery"
              label="Recovery Success"
              metric={metrics.recoverySuccess}
              displayValue={formatRatioPercent(metrics.recoverySuccess)}
              formula="Recovered / recorded recovery attempts"
            />
          <MetricCard
            testId="eval-false-verifications"
            label="False Verifications"
            metric={metrics.falseVerifications}
            displayValue={formatRatioPercent(metrics.falseVerifications)}
            formula="Negative fixed_verified / total fixed_verified"
          />
          <MetricCard
            testId="eval-regressions"
            label="Regressions"
            metric={metrics.regressions}
            displayValue={formatRatioPercent(metrics.regressions)}
            formula="Regressions / flagged findings"
          />
          <MetricCard
            testId="eval-unsupported-coverage"
            label="Unsupported Coverage"
            metric={metrics.unsupportedCoverage}
            displayValue={formatRatioPercent(metrics.unsupportedCoverage)}
            formula="Unsupported cases / total cases"
          />
          <MetricCard
            testId="eval-avg-attempts"
            label="Avg Attempts / Finding"
            metric={metrics.avgAttemptsPerFinding}
            displayValue={formatRatioMean(metrics.avgAttemptsPerFinding, "attempts")}
            formula="Sum of attempts / findings with attempts"
          />
          <MetricCard
            testId="eval-avg-duration"
            label="Avg Duration / Finding"
            metric={metrics.avgDurationMsPerFinding}
            displayValue={formatRatioMean(metrics.avgDurationMsPerFinding, "ms", 0)}
            formula="Sum of duration_ms / findings with duration"
          />
        </div>
      </div>
    </section>
  );
}
