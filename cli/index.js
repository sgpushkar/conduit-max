#!/usr/bin/env node
// Launcher only: CONDUIT itself runs in Docker. No dependencies.
import { spawn, spawnSync } from "node:child_process";
import { chmodSync, existsSync, mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { homedir, hostname } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";
import { Writable } from "node:stream";
import { fileURLToPath } from "node:url";
import { parseArgs } from "node:util";

const HOME = process.env.CONDUIT_HOME || join(homedir(), ".conduit");
const ENV = join(HOME, ".env");
const CHECKS = join(HOME, "server-checks");
const file = (name) => fileURLToPath(new URL(`files/${name}`, import.meta.url));
const PROVIDERS = {
  1: ["Gemini", "gemini-3.5-flash-lite", "https://generativelanguage.googleapis.com/v1beta/models"],
  2: ["Claude", "claude-opus-5-6", "https://api.anthropic.com/v1/messages"],
  3: ["Other (OpenAI-compatible)", "", ""],
};
const HELP = `Usage: conduit <command>

  init [--port 8000]     ask a few questions, then start CONDUIT
  check-server [--name my-server] [--expected-port 8000]... [--yes] [nginx.service ...]
                         read this Linux server's open ports, firewall and services
  status                 show whether CONDUIT is running
  stop                   stop CONDUIT (settings are kept, finished runs are not)

Settings live in ${HOME}`;

class Stop extends Error {}

let prompt;
function ask(question, { secret = false } = {}) {
  if (!prompt) {
    const out = { muted: false };
    const output = new Writable({ write(chunk, _, done) { if (!out.muted) process.stdout.write(chunk); done(); } });
    const lines = [], waiting = [];
    const rl = createInterface({ input: process.stdin, output, terminal: Boolean(process.stdin.isTTY) });
    prompt = { out, lines, waiting, rl, closed: false };
    rl.on("line", (line) => (waiting.length ? waiting.shift().resolve(line) : lines.push(line)));
    rl.on("close", () => { prompt.closed = true; waiting.forEach((w) => w.reject(new Stop("Cancelled."))); });
  }
  process.stdout.write(question);
  prompt.out.muted = secret;
  return new Promise((resolve, reject) => {
    if (prompt.lines.length) resolve(prompt.lines.shift());
    else if (prompt.closed) reject(new Stop("Cancelled."));
    else prompt.waiting.push({ resolve, reject });
  }).then((answer) => {
    prompt.out.muted = false;
    if (secret) process.stdout.write("\n");
    return answer.trim();
  });
}
const yes = async (question, fallback) => {
  const answer = (await ask(`${question} [${fallback ? "Y/n" : "y/N"}] `)).toLowerCase();
  return answer ? answer.startsWith("y") : fallback;
};
async function valid(question, pattern, hint, options) {
  for (;;) {
    const answer = await ask(question, options);
    if (pattern.test(answer)) return answer;
    console.log(hint);
  }
}

const settings = () => Object.fromEntries((existsSync(ENV) ? readFileSync(ENV, "utf8") : "").split(/\r?\n/)
  .map((line) => line.match(/^(\w+)='?(.*?)'?$/)).filter(Boolean).map((m) => [m[1], m[2]]));

function compose(...args) {
  const { conduitImage } = JSON.parse(readFileSync(new URL("package.json", import.meta.url), "utf8"));
  const result = spawnSync("docker", ["compose", "--env-file", ENV, "-f", file("compose.yml"), ...args], {
    stdio: "inherit",
    env: { CONDUIT_IMAGE: conduitImage, ...process.env, CONDUIT_ENV_FILE: ENV, CONDUIT_SERVER_CHECKS: CHECKS },
  });
  if (result.status !== 0) throw new Stop("Docker could not do that. The message above says why.");
}

async function userId() {
  for (;;) {
    const name = await valid("Your GitHub username (only this account sees server checks, Enter to skip): ",
      /^[A-Za-z0-9-]{0,39}$/, "That is not a GitHub username.");
    if (!name) return "";
    try {
      const reply = await fetch(`https://api.github.com/users/${name}`, { signal: AbortSignal.timeout(10000) });
      if (reply.ok) return String((await reply.json()).id);
      console.log(reply.status === 404 ? "GitHub has no such user." : `GitHub answered ${reply.status}. Try again.`);
    } catch {
      console.log("Could not reach GitHub. Try again, or press Enter to skip.");
    }
  }
}

async function configure(port) {
  console.log("Which AI model provider?");
  for (const [key, [name]] of Object.entries(PROVIDERS)) console.log(`  ${key}. ${name}`);
  const [, suggested, address] = PROVIDERS[await valid("Choose 1, 2 or 3: ", /^[123]$/, "Type 1, 2 or 3.")];
  const url = address || await valid("API address (https://.../chat/completions): ",
    /^https:\/\/[A-Za-z0-9.-]+(:443)?\/[^\s'?#]*$/, "It must start with https:// and have no ? or #.");
  const model = await valid(`Model${suggested ? ` (Enter for ${suggested})` : ""}: `,
    suggested ? /^[\w.:\/-]*$/ : /^[\w.:\/-]+$/, "Letters, numbers and . : / - only.") || suggested;
  const key = await valid("API key (not shown): ", /^[\x21-\x26\x28-\x7e]+$/, "That does not look like a key.", { secret: true });
  const owner = await userId();
  const real = await yes("Scan your own GitHub repositories? Say yes only for code you trust.", false);
  mkdirSync(HOME, { recursive: true, mode: 0o700 });
  // Create or tighten the file before the key goes in.
  writeFileSync(ENV, "", { mode: 0o600 });
  chmodSync(ENV, 0o600);
  writeFileSync(ENV, Object.entries({
    LLM_API_KEY: key, LLM_MODEL: model, LLM_API_URL: url, CONDUIT_OWNER_ID: owner,
    CONDUIT_ALLOW_REMOTE_RUNS: real ? 1 : 0, SANDBOX_PORT: port,
  }).map(([name, value]) => `${name}='${value}'\n`).join(""));
}

async function init({ port = "8000" }) {
  if (!/^\d{2,5}$/.test(port) || Number(port) > 65535) throw new Stop("--port must be a number up to 65535.");
  if (spawnSync("docker", ["compose", "version"], { stdio: "ignore" }).status !== 0)
    throw new Stop("Docker with Compose is needed: https://docs.docker.com/get-docker/");
  if (spawnSync("docker", ["info"], { stdio: "ignore" }).status !== 0)
    throw new Stop("Docker is installed, but not running or not allowed for this user.");
  if (!existsSync(ENV) || await yes(`Settings already exist in ${ENV}. Replace them?`, false)) await configure(port);
  prompt?.rl.close();
  mkdirSync(CHECKS, { recursive: true });
  compose("up", "-d", "--no-build");
  const address = `http://localhost:${settings().SANDBOX_PORT || "8000"}`;
  process.stdout.write("Starting");
  for (let tries = 0; tries < 60; tries++) {
    try {
      if ((await fetch(`${address}/health`, { signal: AbortSignal.timeout(2000) })).ok) {
        console.log(`\nCONDUIT is running: ${address}\nSign in there with a GitHub token.`);
        return;
      }
    } catch { /* not up yet */ }
    process.stdout.write(".");
    await new Promise((done) => setTimeout(done, 1500));
  }
  throw new Stop("\nCONDUIT did not start in time. See: docker logs conduit-sandbox");
}

async function checkServer(options, services) {
  if (process.platform !== "linux") throw new Stop("check-server works only on Linux: it reads the machine it runs on.");
  if (!settings().CONDUIT_OWNER_ID)
    throw new Stop("Run `conduit init` first and give your GitHub username: only that account can see the result.");
  const name = options.name ?? hostname().replace(/[^A-Za-z0-9_-]+/g, "-").slice(0, 64);
  if (!/^[A-Za-z0-9_-]{1,64}$/.test(name) || name === "sample-server") throw new Stop("--name: letters, numbers, - and _ only.");
  console.log(`Reads open ports, firewall rules, the web proxy, the system version${services.length ? ` and ${services.join(", ")}` : ""}.
It changes nothing and sends nothing. The result stays in ${CHECKS}.`);
  if (!options.yes && !await yes("Continue?", true)) throw new Stop("Nothing was read.");
  const root = process.getuid() === 0;
  const sudo = !root && (options.yes || await yes("Use sudo? Without it, firewall rules and port owners are usually hidden.", true));
  prompt?.rl.close();
  const command = [...(sudo ? ["sudo"] : []), "bash", file("server_check.sh"),
    ...(options["expected-port"] ?? []).flatMap((p) => ["--expected-port", p]), ...services];
  const child = spawn(command[0], command.slice(1), { stdio: ["inherit", "pipe", "inherit"] });
  const chunks = [];
  child.stdout.on("data", (chunk) => chunks.push(chunk));
  const code = await new Promise((done) => { child.on("error", () => done(1)); child.on("close", done); });
  if (code !== 0) throw new Stop("The check did not finish. Nothing was saved.");
  mkdirSync(CHECKS, { recursive: true });
  const target = join(CHECKS, `${name}.txt`);
  writeFileSync(`${target}.new`, Buffer.concat(chunks), { mode: 0o644 });
  renameSync(`${target}.new`, target); // never a half-written result
  console.log(`Saved. In CONDUIT, open "Deployment targets" and choose ${name}. It can be used for 24 hours.`);
}

try {
  const { values, positionals: [command, ...rest] } = parseArgs({
    allowPositionals: true,
    options: { port: { type: "string" }, name: { type: "string" }, "expected-port": { type: "string", multiple: true },
      yes: { type: "boolean" }, help: { type: "boolean" } },
  });
  if (values.help || !command) console.log(HELP);
  else if (command === "init") await init(values);
  else if (command === "check-server") await checkServer(values, rest);
  else if (command === "status" || command === "stop") {
    if (!existsSync(ENV)) throw new Stop("CONDUIT is not set up yet. Run: conduit init");
    compose(...(command === "status" ? ["ps"] : ["down"]));
  } else throw new Stop(`Unknown command: ${command}\n\n${HELP}`);
} catch (error) {
  if (!(error instanceof Stop) && !String(error.code).startsWith("ERR_PARSE_ARGS")) throw error;
  console.error(error.message);
  process.exitCode = 1;
} finally {
  prompt?.rl.close();
}
