import type { Step } from "../components/AgentWork";
import type { AgentId } from "./contracts";

export type Tone = "plain" | "dim" | "good" | "warn" | "bad";
export interface ScreenLine { text: string; tone: Tone; mono?: boolean }

const STEP_KEYS: Record<AgentId, string> = {
  repo_analyzer: "analyzer", scanner: "scanner", inspector: "inspector", infra_analyzer: "infra",
  coder: "coder", reviewer: "reviewer", tester: "tester",
};
const MAX_DIFF = 12;

/** The step each agent's screen shows: what it is doing, or the last thing it did. */
export function stepOf(steps: Step[], agent: AgentId): Step | undefined {
  const own = steps.filter(s => s.key === STEP_KEYS[agent] || s.key.startsWith(`${STEP_KEYS[agent]}-`));
  const begun = own.filter(s => s.status !== "waiting");
  return begun[begun.length - 1] ?? own[own.length - 1];
}

/** What is written on an agent's screen, below its title. Only what the run recorded. */
export function screenLines(step?: Step): ScreenLine[] {
  const evidence = step?.evidence;
  if (!evidence) return [];
  if (evidence.kind === "text") return [{ text: evidence.text, tone: "plain" }];
  if (evidence.kind === "checks") return evidence.checks.map(c => ({
    text: `${c.status}  ${c.name}`, tone: c.status === "passed" ? "good" : c.status === "failed" ? "bad" : "warn", mono: true }));
  if (evidence.kind === "findings") return evidence.items.slice(0, 4).flatMap<ScreenLine>(f => [
    { text: `${f.severity}  ${f.where}`, tone: ["critical", "high"].includes(f.severity) ? "bad" : "warn", mono: true },
    { text: f.message, tone: "plain" }]);
  const body = evidence.diff.split("\n").filter(l => l && !/^(diff --git|index |--- |\+\+\+ |@@)/.test(l));
  const changed = body.filter(l => /^[+-]\s*\S/.test(l));
  const lines = body.length > MAX_DIFF ? changed : body;
  const shown = lines.slice(0, MAX_DIFF).map<ScreenLine>(text => ({ text, mono: true,
    tone: text[0] === "+" ? "good" : text[0] === "-" ? "bad" : "dim" }));
  if (lines.length > MAX_DIFF) shown.push({ text: `and ${lines.length - MAX_DIFF} more lines`, tone: "dim" });
  return shown;
}
