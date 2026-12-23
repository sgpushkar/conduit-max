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
    bg: "var(--emerald-soft, rgba(74, 222, 155, 0.10))",
    borderColor: "var(--emerald-border, rgba(74, 222, 155, 0.30))",
    color: "var(--emerald, #4ade9b)",
    label: "PASSED",
  },
  failed: {
    bg: "var(--crimson-soft, rgba(255, 107, 74, 0.10))",
    borderColor: "var(--crimson-border, rgba(255, 107, 74, 0.30))",
    color: "var(--crimson, #ff6b4a)",
    label: "FAILED — FALSE VERIFICATION DETECTED",
  },
  unavailable: {
    bg: "var(--bg-card-hover, #1e0c0d)",
    borderColor: "var(--border-hover, #551a1e)",
    color: "var(--fg-muted, #bfa3a1)",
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
        background: "var(--bg-input, #0f0708)",
        borderStyle: "solid",
        borderWidth: 1,
        borderColor: metric.status === "unavailable" ? "var(--border-subtle, #341416)" : "var(--border-hover, #551a1e)",
        borderRadius: 12,
        padding: 12,
        display: "flex",
        flexDirection: "column",
        gap: 4,
      }}
    >
      <div style={{ fontSize: 12, color: "var(--fg-muted, #bfa3a1)" }}>{label}</div>
      <div
        data-testid={testId}
        style={{
          fontSize: 16,
          fontWeight: 600,
          color: metric.status === "unavailable" ? "var(--fg-muted, #bfa3a1)" : "var(--fg-main, #f5e9e6)",
        }}
      >
        {displayValue}
      </div>
      <div style={{ fontSize: 12, color: "var(--fg-dim, #957775)" }}>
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
        borderColor: "var(--border-subtle, #341416)",
        borderRadius: 18,
        padding: 16,
        background: "var(--bg-card, #170a0b)",
        color: "var(--fg-main, #f5e9e6)",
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
          <p style={{ margin: "4px 0 0", fontSize: 12, color: "var(--fg-muted, #bfa3a1)" }}>
            Independent benchmark metrics — separate from live run execution. Sources:{" "}
            <code>{dataset.label_sources.join(", ")}</code>
            {dataset.synthetic ? " · Synthetic fixture" : ""}
            {" · "}Cases: <strong data-testid="eval-total-cases">{metrics.totalCases}</strong>
          </p>
        </div>

        {datasets && datasets.length > 0 && onSelectDataset && (
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <label htmlFor="eval-dataset-select" style={{ fontSize: 12, color: "var(--fg-muted, #bfa3a1)" }}>
              Dataset
            </label>
            <select
              id="eval-dataset-select"
              name="eval-dataset"
              value={dataset.id}
              onChange={(e) => onSelectDataset(e.target.value)}
              style={{
                background: "var(--bg-input, #0f0708)",
                color: "var(--fg-main, #f5e9e6)",
                borderStyle: "solid",
                borderWidth: 1,
                borderColor: "var(--border-subtle, #341416)",
                borderRadius: 12,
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
          borderRadius: 12,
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
        <h4 style={{ margin: "0 0 8px", fontSize: 13, color: "var(--fg-muted, #bfa3a1)" }}>Confusion Matrix</h4>
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(120px, 1fr))",
            gap: 8,
          }}
        >
          <div
            style={{
              background: "var(--bg-input, #0f0708)",
              borderStyle: "solid",
              borderWidth: 1,
              borderColor: "var(--border-subtle, #341416)",
              borderRadius: 12,
              padding: 10,
            }}
          >
            <div style={{ fontSize: 12, color: "var(--fg-muted, #bfa3a1)" }}>True Positives (TP)</div>
            <div data-testid="eval-tp" style={{ fontSize: 18, fontWeight: 700 }}>
              {metrics.tp}
            </div>
          </div>
          <div
            style={{
              background: "var(--bg-input, #0f0708)",
              borderStyle: "solid",
              borderWidth: 1,
              borderColor: "var(--border-subtle, #341416)",
              borderRadius: 12,
              padding: 10,
            }}
          >
            <div style={{ fontSize: 12, color: "var(--fg-muted, #bfa3a1)" }}>False Positives (FP)</div>
            <div data-testid="eval-fp" style={{ fontSize: 18, fontWeight: 700 }}>
              {metrics.fp}
            </div>
          </div>
          <div
            style={{
              background: "var(--bg-input, #0f0708)",
              borderStyle: "solid",
              borderWidth: 1,
              borderColor: "var(--border-subtle, #341416)",
              borderRadius: 12,
              padding: 10,
            }}
          >
            <div style={{ fontSize: 12, color: "var(--fg-muted, #bfa3a1)" }}>True Negatives (TN)</div>
            <div data-testid="eval-tn" style={{ fontSize: 18, fontWeight: 700 }}>
              {metrics.tn}
            </div>
          </div>
          <div
            style={{
              background: "var(--bg-input, #0f0708)",
              borderStyle: "solid",
              borderWidth: 1,
              borderColor: "var(--border-subtle, #341416)",
              borderRadius: 12,
              padding: 10,
            }}
          >
            <div style={{ fontSize: 12, color: "var(--fg-muted, #bfa3a1)" }}>False Negatives (FN)</div>
            <div data-testid="eval-fn" style={{ fontSize: 18, fontWeight: 700 }}>
              {metrics.fn}
            </div>
          </div>
        </div>
      </div>

      <div>
        <h4 style={{ margin: "0 0 8px", fontSize: 13, color: "var(--fg-muted, #bfa3a1)" }}>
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
