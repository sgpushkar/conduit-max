// A fake `docker` stands in for the real one, so these run anywhere without starting anything.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { chmodSync, existsSync, mkdtempSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { delimiter, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const CLI = fileURLToPath(new URL("index.js", import.meta.url));
const posix = process.platform === "linux";

function setup() {
  const dir = mkdtempSync(join(tmpdir(), "conduit-cli-"));
  writeFileSync(join(dir, "docker"), `#!/bin/sh\necho "$@" >> "${dir}/calls"\n`);
  chmodSync(join(dir, "docker"), 0o755);
  return { dir, home: join(dir, "home"), env: join(dir, "home", ".env") };
}
function run({ dir, home }, args, input = "") {
  return new Promise((resolve) => {
    const child = spawn(process.execPath, [CLI, ...args], {
      env: { ...process.env, CONDUIT_HOME: home, PATH: dir + delimiter + process.env.PATH } });
    let out = "";
    child.stdout.on("data", (d) => (out += d));
    child.stderr.on("data", (d) => (out += d));
    child.on("close", (code) => resolve({ code, out }));
    child.stdin.end(input);
  });
}

test("help, unknown commands and bad options", async () => {
  const s = setup();
  assert.match((await run(s, [])).out, /Usage: conduit/);
  assert.equal((await run(s, ["nope"])).code, 1);
  assert.equal((await run(s, ["init", "--what"])).code, 1);
  assert.match((await run(s, ["stop"])).out, /not set up yet/);
});

test("init writes private settings, hides the key and keeps them the second time", { skip: !posix }, async () => {
  const s = setup();
  const server = createServer((_, reply) => reply.end("{}")).listen(0, "127.0.0.1");
  await new Promise((ready) => server.on("listening", ready));
  const port = String(server.address().port);
  const first = await run(s, ["init", "--port", port], "9\n1\n\nbad'key\ngood-key$1\n\ny\n");
  assert.equal(first.code, 0, first.out);
  assert.ok(!first.out.includes("good-key"));
  const saved = readFileSync(s.env, "utf8");
  assert.match(saved, /LLM_API_KEY='good-key\$1'\nLLM_MODEL='gemini-3.5-flash-lite'/);
  assert.match(saved, /CONDUIT_ALLOW_REMOTE_RUNS='1'/);
  assert.equal(statSync(s.env).mode & 0o777, 0o600);
  assert.match(readFileSync(join(s.dir, "calls"), "utf8"), /up -d --no-build/);
  assert.equal((await run(s, ["init"], "\n")).code, 0);
  assert.equal(readFileSync(s.env, "utf8"), saved);
  server.close();
});

test("init that is cancelled saves nothing", { skip: !posix }, async () => {
  const s = setup();
  const { code, out } = await run(s, ["init"], "1\n");
  assert.equal(code, 1);
  assert.match(out, /Cancelled/);
  assert.ok(!existsSync(s.env));
});

test("check-server refuses to run where it cannot help", async () => {
  const s = setup();
  const { code, out } = await run(s, ["check-server", "--yes"]);
  assert.equal(code, 1);
  assert.match(out, posix ? /conduit init/ : /only on Linux/);
});
