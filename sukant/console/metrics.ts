import type { FindingLayer } from "./contracts";

export type AdjudicatedLabel = "positive" | "negative";

export type ReportedFindingOutcome =
  | "fixed_verified"
  | "unresolved"
  | "partial"
  | "not_applicable"
  | "not_reported";

export interface EvaluationCase {
  id: string;
  source_label: "Y08" | "S09";
  layer: FindingLayer;
  adjudicated_label: AdjudicatedLabel;
  system_flagged: boolean;
  reported_outcome: ReportedFindingOutcome;
  regression: boolean;
  unsupported_coverage: boolean;
  attempts: number | null;
  duration_ms: number | null;
  remediation_accepted?: boolean | null;
  workflow_completed?: boolean | null;
  recovery_succeeded?: boolean | null;
  verification_succeeded?: boolean | null;
  notes: string;
}

export interface EvaluationDataset {
  id: string;
  name: string;
  description: string;
  schema_version: string;
  label_sources: string[];
  synthetic: boolean;
  cases: EvaluationCase[];
}

export type RatioMetric =
  | { status: "ok"; value: number; numerator: number; denominator: number }
  | { status: "unavailable"; numerator: 0; denominator: 0; reason: string };

export type EvaluationGateStatus = "passed" | "failed" | "unavailable";

export interface EvaluationMetrics {
  datasetId: string;
  datasetName: string;
  totalCases: number;
  tp: number;
  fp: number;
  tn: number;
  fn: number;
  precision: RatioMetric;
  recall: RatioMetric;
  falsePositiveRate: RatioMetric;
  verificationShare: RatioMetric;
  regressions: RatioMetric;
  unsupportedCoverage: RatioMetric;
  falseVerifications: RatioMetric;
  remediationAcceptance: RatioMetric;
  workflowCompletion: RatioMetric;
  recoverySuccess: RatioMetric;
  verificationSuccess: RatioMetric;
  avgAttemptsPerFinding: RatioMetric;
  avgDurationMsPerFinding: RatioMetric;
  gateStatus: EvaluationGateStatus;
  gatePassed: boolean;
  gateReason: string;
}

function makeRatio(numerator: number, denominator: number, emptyReason: string): RatioMetric {
  if (denominator <= 0) {
    return {
      status: "unavailable",
      numerator: 0,
      denominator: 0,
      reason: emptyReason,
    };
  }
  return {
    status: "ok",
    value: numerator / denominator,
    numerator,
    denominator,
  };
}

export function calculateEvaluationMetrics(dataset: EvaluationDataset): EvaluationMetrics {
  const cases = dataset.cases;
  function observed(field: "remediation_accepted" | "workflow_completed" |
                           "recovery_succeeded" | "verification_succeeded", reason: string) {
    const measured = cases.filter(c => typeof c[field] === "boolean");
    return makeRatio(measured.filter(c => c[field] === true).length, measured.length, reason);
  }
  let tp = 0;
  let fp = 0;
  let tn = 0;
  let fn = 0;
  let flaggedCount = 0;
  let verifiedFixCount = 0;
  let markedFixedVerifiedCount = 0;
  let falseVerificationCount = 0;
  let regressionCount = 0;
  let unsupportedCoverageCount = 0;
  let attemptsSum = 0;
  let attemptsCount = 0;
  let durationSumMs = 0;
  let durationCount = 0;

  for (const c of cases) {
    if (c.adjudicated_label === "positive" && c.system_flagged) {
      tp += 1;
    } else if (c.adjudicated_label === "negative" && c.system_flagged) {
      fp += 1;
    } else if (c.adjudicated_label === "negative" && !c.system_flagged) {
      tn += 1;
    } else {
      fn += 1;
    }

    if (c.system_flagged) {
      flaggedCount += 1;
      if (c.regression) {
        regressionCount += 1;
      }
      if (typeof c.attempts === "number" && Number.isFinite(c.attempts)) {
        attemptsSum += c.attempts;
        attemptsCount += 1;
      }
      if (typeof c.duration_ms === "number" && Number.isFinite(c.duration_ms)) {
        durationSumMs += c.duration_ms;
        durationCount += 1;
      }
    }

    if (c.reported_outcome === "fixed_verified") {
      markedFixedVerifiedCount += 1;
      if (c.adjudicated_label === "negative") {
        falseVerificationCount += 1;
      } else {
        verifiedFixCount += 1;
      }
    }

    if (c.unsupported_coverage) {
      unsupportedCoverageCount += 1;
    }
  }

  const precision = makeRatio(tp, tp + fp, "No flagged findings (TP + FP = 0)");
  const recall = makeRatio(tp, tp + fn, "No adjudicated positive cases (TP + FN = 0)");
  const falsePositiveRate = makeRatio(fp, fp + tn, "No adjudicated negative cases (FP + TN = 0)");
  const verificationShare = makeRatio(
    verifiedFixCount,
    flaggedCount,
    "No flagged findings to verify (denominator = 0)"
  );
  const regressions = makeRatio(
    regressionCount,
    flaggedCount,
    "No flagged findings evaluated for regressions (denominator = 0)"
  );
  const unsupportedCoverage = makeRatio(
    unsupportedCoverageCount,
    cases.length,
    "No evaluation cases in dataset (denominator = 0)"
  );
  const falseVerifications = makeRatio(
    falseVerificationCount,
    markedFixedVerifiedCount,
    "No cases marked fixed_verified (denominator = 0)"
  );
  const avgAttemptsPerFinding = makeRatio(
    attemptsSum,
    attemptsCount,
    "No findings with recorded attempt counts (denominator = 0)"
  );
  const avgDurationMsPerFinding = makeRatio(
    durationSumMs,
    durationCount,
    "No findings with recorded duration (denominator = 0)"
  );

  let gateStatus: EvaluationGateStatus;
  let gatePassed: boolean;
  let gateReason: string;

  if (cases.length === 0) {
    gateStatus = "unavailable";
    gatePassed = false;
    gateReason = "Empty dataset — no independently labeled evaluation cases available.";
  } else if (falseVerificationCount > 0) {
    gateStatus = "failed";
    gatePassed = false;
    gateReason = `False verification detected: ${falseVerificationCount} independently adjudicated negative case(s) marked fixed_verified.`;
  } else {
    gateStatus = "passed";
    gatePassed = true;
    gateReason = "No false verifications detected across independently labeled cases.";
  }

  return {
    datasetId: dataset.id,
    datasetName: dataset.name,
    totalCases: cases.length,
    tp,
    fp,
    tn,
    fn,
    precision,
    recall,
    falsePositiveRate,
    verificationShare,
    regressions,
    unsupportedCoverage,
    falseVerifications,
    remediationAcceptance: observed("remediation_accepted", "No recorded remediation decisions"),
    workflowCompletion: observed("workflow_completed", "No recorded workflow outcomes"),
    recoverySuccess: observed("recovery_succeeded", "No recorded recovery attempts"),
    verificationSuccess: observed("verification_succeeded", "No recorded verification attempts"),
    avgAttemptsPerFinding,
    avgDurationMsPerFinding,
    gateStatus,
    gatePassed,
    gateReason,
  };
}

export function formatRatioPercent(metric: RatioMetric): string {
  if (metric.status === "unavailable") {
    return "unavailable";
  }
  const pct = (metric.value * 100).toFixed(1);
  return `${metric.numerator} / ${metric.denominator} (${pct}%)`;
}

export function formatRatioMean(metric: RatioMetric, unit: string, decimals = 2): string {
  if (metric.status === "unavailable") {
    return "unavailable";
  }
  return `${metric.numerator} / ${metric.denominator} (${metric.value.toFixed(decimals)} ${unit})`;
}
