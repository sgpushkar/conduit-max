import type { AttackOutcome, AttackReport } from "../lib/api";

const ATTACK_BADGE: Record<AttackOutcome["attack"], { label: string; color: string; bg: string }> = {
  breached: { label: "Breached", color: "var(--crimson)", bg: "var(--crimson-soft)" },
  blocked: { label: "Blocked", color: "var(--emerald)", bg: "var(--emerald-soft)" },
  unknown: { label: "Could not confirm", color: "var(--amber)", bg: "var(--amber-soft)" },
};

const NORMAL_BADGE: Record<AttackOutcome["normal"], { label: string; color: string; bg: string }> = {
  works: { label: "Works", color: "var(--emerald)", bg: "var(--emerald-soft)" },
  broken: { label: "Broken", color: "var(--crimson)", bg: "var(--crimson-soft)" },
};

function StatusBadge({ label, color, bg }: { label: string; color: string; bg: string }) {
  return (
    <span
      style={{
        display: "inline-block",
        fontSize: "12px",
        fontWeight: 700,
        padding: "2px 8px",
        borderRadius: 999,
        color,
        background: bg,
      }}
    >
      {label}
    </span>
  );
}

function AttackCell({ outcome }: { outcome: AttackOutcome | null }) {
  if (!outcome) {
    return <span style={{ fontSize: "12px", color: "var(--fg-muted)" }}>Not run yet</span>;
  }
  const badge = ATTACK_BADGE[outcome.attack];
  return (
    <div style={{ display: "flex", flexDirection: "column", alignItems: "flex-start", gap: 4, minWidth: 0 }}>
      <StatusBadge label={badge.label} color={badge.color} bg={badge.bg} />
      {outcome.observed && (
        <span
          style={{
            fontSize: "12px",
            fontFamily: "var(--font-mono)",
            color: "var(--fg-muted)",
            overflowWrap: "anywhere",
            lineHeight: 1.4,
          }}
        >
          {outcome.observed}
        </span>
      )}
    </div>
  );
}

function NormalCell({ outcome }: { outcome: AttackOutcome | null }) {
  if (!outcome) {
    return <span style={{ fontSize: "12px", color: "var(--fg-muted)" }}>Not run yet</span>;
  }
  const badge = NORMAL_BADGE[outcome.normal];
  return <StatusBadge label={badge.label} color={badge.color} bg={badge.bg} />;
}

const cellStyle: React.CSSProperties = {
  padding: "8px 10px",
  borderTop: "1px solid var(--border-subtle)",
  textAlign: "left",
  verticalAlign: "top",
  fontSize: "12px",
  overflowWrap: "anywhere",
};

const headerStyle: React.CSSProperties = {
  padding: "8px 10px",
  textAlign: "left",
  fontSize: "12px",
  fontWeight: 600,
  color: "var(--fg-dim)",
  overflowWrap: "anywhere",
};

export default function AttackReplay({ report }: { report: AttackReport }) {
  return (
    <section style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <h3 style={{ margin: 0, fontSize: "15px", fontWeight: 700 }}>Attack replay</h3>

      {report.attacks.length === 0 ? (
        <p style={{ margin: 0, fontSize: "13px", color: "var(--fg-muted)", lineHeight: 1.5 }}>
          {report.note}
        </p>
      ) : (
        <>
          <p style={{ margin: 0, fontSize: "13px", color: "var(--fg-muted)", lineHeight: 1.5 }}>
            CONDUIT ran the same attack on the original code and on the fix.
          </p>

          {report.attacks.map((attack, idx) => (
            <article
              key={`${attack.file}:${attack.line}:${attack.title}:${idx}`}
              style={{
                background: "var(--bg-input)",
                border: "1px solid var(--border-subtle)",
                borderRadius: 12,
                overflow: "hidden",
              }}
            >
              <div
                style={{
                  display: "flex",
                  flexWrap: "wrap",
                  alignItems: "baseline",
                  justifyContent: "space-between",
                  gap: 8,
                  padding: "10px 14px",
                  background: "var(--bg-subtle)",
                  borderBottom: "1px solid var(--border-subtle)",
                }}
              >
                <b style={{ fontSize: "13px", overflowWrap: "anywhere" }}>{attack.title}</b>
                <span
                  style={{
                    fontSize: "12px",
                    fontFamily: "var(--font-mono)",
                    color: "var(--fg-dim)",
                    overflowWrap: "anywhere",
                  }}
                >
                  {attack.file}:{attack.line}
                </span>
              </div>

              {attack.payload && (
                <div
                  style={{
                    padding: "10px 14px",
                    borderBottom: "1px solid var(--border-subtle)",
                    display: "flex",
                    flexDirection: "column",
                    gap: 4,
                  }}
                >
                  <span style={{ fontSize: "12px", color: "var(--fg-dim)", fontWeight: 600 }}>
                    Attack input
                  </span>
                  <code
                    style={{
                      fontSize: "12px",
                      fontFamily: "var(--font-mono)",
                      color: "var(--fg-muted)",
                      overflowWrap: "anywhere",
                      whiteSpace: "pre-wrap",
                      lineHeight: 1.5,
                    }}
                  >
                    {attack.payload}
                  </code>
                </div>
              )}

              <table style={{ width: "100%", tableLayout: "fixed", borderCollapse: "collapse" }}>
                <thead>
                  <tr>
                    <th style={{ ...headerStyle, width: "26%" }} />
                    <th scope="col" style={headerStyle}>
                      Before the fix
                    </th>
                    <th scope="col" style={headerStyle}>
                      After the fix
                    </th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <th scope="row" style={{ ...cellStyle, fontWeight: 600, color: "var(--fg-dim)" }}>
                      Attack
                    </th>
                    <td style={cellStyle}>
                      <AttackCell outcome={attack.before} />
                    </td>
                    <td style={cellStyle}>
                      <AttackCell outcome={attack.after} />
                    </td>
                  </tr>
                  <tr>
                    <th scope="row" style={{ ...cellStyle, fontWeight: 600, color: "var(--fg-dim)" }}>
                      Normal use
                    </th>
                    <td style={cellStyle}>
                      <NormalCell outcome={attack.before} />
                    </td>
                    <td style={cellStyle}>
                      <NormalCell outcome={attack.after} />
                    </td>
                  </tr>
                </tbody>
              </table>
            </article>
          ))}
        </>
      )}
    </section>
  );
}
