import React from "react";
import { EvidenceRef, Observation } from "./contracts";

export interface DisconnectGap {
  target_id: string;
  disconnected_at?: string;
  reason: string;
  affected_domains: string[];
  follow_up_required: boolean;
  host_action_allowed?: false;
}

export interface InspectionFeedProps {
  observations: Observation[];
  disconnectGap?: DisconnectGap | null;
  zeroCodeFindings?: boolean;
  scenarioLabel?: string;
}

function formatFactValue(value: unknown): string {
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  if (value === null || value === undefined) return "unavailable";
  return JSON.stringify(value);
}

function EvidenceRefList({ refs }: { refs: EvidenceRef[] }) {
  if (refs.length === 0) {
    return (
      <p style={{ margin: 0, fontSize: 12, color: "var(--fg-muted, #bfa3a1)" }}>
        No linked evidence references recorded.
      </p>
    );
  }

  return (
    <ul style={{ margin: "6px 0 0", paddingLeft: 18, display: "flex", flexDirection: "column", gap: 6 }}>
      {refs.map((ev) => (
        <li key={ev.id} style={{ fontSize: 12, color: "var(--fg-muted, #bfa3a1)" }}>
          <div>
            <strong>{ev.id}</strong> · <code>{ev.source_agent}</code> · <span>{ev.source_type}</span>{" "}
            · ref <code>{ev.ref_id}</code> · <span style={{ color: "var(--fg-dim, #957775)" }}>{ev.captured_at}</span>
          </div>
          <pre
            style={{
              margin: "4px 0",
              padding: "6px 8px",
              borderRadius: 12,
              background: "var(--bg-input, #0f0708)",
              border: "1px solid var(--border-subtle, #341416)",
              color: "var(--fg-main, #f5e9e6)",
              fontSize: 11,
              whiteSpace: "pre-wrap",
              wordBreak: "break-word",
            }}
          >
            {ev.excerpt_redacted}
          </pre>
          {ev.limitations.length > 0 && (
            <div style={{ fontSize: 11, color: "var(--amber, #f5c04a)" }}>
              Limitations: {ev.limitations.join(" | ")}
            </div>
          )}
        </li>
      ))}
    </ul>
  );
}

export default function InspectionFeed({
  observations,
  disconnectGap = null,
  zeroCodeFindings = false,
  scenarioLabel,
}: InspectionFeedProps) {
  return (
    <section
      aria-label="Inspection Feed"
      style={{
        border: "1px solid var(--border-subtle, #341416)",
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
          alignItems: "center",
          gap: 8,
        }}
      >
        <div>
          <h3 style={{ margin: 0, fontSize: 16 }}>Read-Only Inspection Feed</h3>
          <p style={{ margin: "4px 0 0", fontSize: 12, color: "var(--fg-muted, #bfa3a1)" }}>
            Masked observations, linked evidence references, and inspection limitations. No host actions are executed.
          </p>
        </div>
        {scenarioLabel && (
          <span
            style={{
              fontSize: 11,
              fontWeight: 600,
              padding: "4px 10px",
              borderRadius: 999,
              background: "var(--bg-card-hover, #1e0c0d)",
              color: "var(--fg-main, #f5e9e6)",
              border: "1px solid var(--border-subtle, #341416)",
            }}
          >
            {scenarioLabel}
          </span>
        )}
      </header>

      {zeroCodeFindings && (
        <div
          role="status"
          data-testid="zero-code-findings-notice"
          style={{
            padding: 10,
            borderRadius: 12,
            background: "var(--bg-input, #0f0708)",
            border: "1px solid var(--border-subtle, #341416)",
            fontSize: 13,
            color: "var(--fg-muted, #bfa3a1)",
          }}
        >
          <strong>Code findings: 0</strong> — No code findings reported in this scope. Infrastructure observations remain read-only.
        </div>
      )}

      {disconnectGap && (
        <div
          role="alert"
          data-testid="c2-disconnect-gap"
          style={{
            padding: 12,
            borderRadius: 12,
            background: "var(--amber-soft, rgba(245, 192, 74, 0.10))",
            border: "1px solid var(--amber-border, rgba(245, 192, 74, 0.30))",
            color: "var(--amber, #f5c04a)",
            display: "flex",
            flexDirection: "column",
            gap: 6,
          }}
        >
          <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", gap: 6 }}>
            <strong style={{ fontSize: 13 }}>
              Disconnect Follow-Up Gap — Target: {disconnectGap.target_id}
            </strong>
            <span style={{ fontSize: 11, fontWeight: 600 }}>
              no host action
            </span>
          </div>
          <p style={{ margin: 0, fontSize: 12 }}>{disconnectGap.reason}</p>
          <div style={{ fontSize: 12 }}>
            Affected follow-up domains:{" "}
            <strong>{disconnectGap.affected_domains.join(", ") || "unspecified"}</strong>
            {disconnectGap.disconnected_at ? ` · Disconnected at ${disconnectGap.disconnected_at}` : ""}
          </div>
          <div style={{ fontSize: 11, color: "var(--amber, #f5c04a)" }}>
            Follow-up required: {disconnectGap.follow_up_required ? "yes" : "no"} · Read-only gap recorded; reconnect must be performed outside this console. No host action available.
          </div>
        </div>
      )}

      {observations.length === 0 ? (
        <p style={{ margin: 0, fontSize: 13, color: "var(--fg-muted, #bfa3a1)" }}>
          No masked observations recorded.
        </p>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          {observations.map((obs) => {
            const factEntries = Object.entries(obs.facts);
            return (
              <article
                key={obs.id}
                aria-label={`Observation ${obs.id}`}
                data-testid={`observation-${obs.id}`}
                style={{
                  border: "1px solid var(--border-subtle, #341416)",
                  borderRadius: 12,
                  padding: 12,
                  background: "var(--bg-input, #0f0708)",
                  display: "flex",
                  flexDirection: "column",
                  gap: 8,
                }}
              >
                <div
                  style={{
                    display: "flex",
                    flexWrap: "wrap",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: 8,
                  }}
                >
                  <div style={{ fontSize: 13 }}>
                    <strong>{obs.id}</strong> · Target: <code>{obs.target_id}</code> · Domain:{" "}
                    <code>{obs.domain}</code>
                  </div>
                  <span
                    style={{
                      fontSize: 11,
                      padding: "2px 8px",
                      borderRadius: 999,
                      background: "var(--bg-card-hover, #1e0c0d)",
                      color: "var(--fg-muted, #bfa3a1)",
                      border: "1px solid var(--border-subtle, #341416)",
                    }}
                  >
                    masked
                  </span>
                </div>

                <p style={{ margin: 0, fontSize: 13, color: "var(--fg-main, #f5e9e6)" }}>{obs.summary}</p>

                {factEntries.length > 0 && (
                  <dl
                    style={{
                      margin: 0,
                      display: "grid",
                      gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))",
                      gap: 8,
                      padding: 8,
                      borderRadius: 12,
                      background: "var(--bg-card, #170a0b)",
                      border: "1px solid var(--border-subtle, #341416)",
                    }}
                  >
                    {factEntries.map(([key, value]) => (
                      <div key={key}>
                        <dt style={{ fontSize: 11, color: "var(--fg-muted, #bfa3a1)" }}>{key}</dt>
                        <dd style={{ margin: "2px 0 0", fontSize: 12, color: "var(--fg-main, #f5e9e6)", wordBreak: "break-word" }}>
                          <code>{formatFactValue(value)}</code>
                        </dd>
                      </div>
                    ))}
                  </dl>
                )}

                <div>
                  <h4 style={{ margin: 0, fontSize: 12, color: "var(--fg-muted, #bfa3a1)" }}>Linked Evidence</h4>
                  <EvidenceRefList refs={obs.evidence_refs} />
                </div>

                <div>
                  <h4 style={{ margin: 0, fontSize: 12, color: "var(--amber, #f5c04a)" }}>Limitations</h4>
                  {obs.limitations.length === 0 ? (
                    <p style={{ margin: "4px 0 0", fontSize: 12, color: "var(--fg-muted, #bfa3a1)" }}>
                      None reported.
                    </p>
                  ) : (
                    <ul style={{ margin: "4px 0 0", paddingLeft: 18, fontSize: 12, color: "var(--amber, #f5c04a)" }}>
                      {obs.limitations.map((lim, idx) => (
                        <li key={idx}>{lim}</li>
                      ))}
                    </ul>
                  )}
                </div>
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}
