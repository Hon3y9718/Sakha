#!/usr/bin/env node
// Runs agentos; if missing, installs the checksum-verified release wheel with uv first.
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const { version } = JSON.parse(readFileSync(new URL("../package.json", import.meta.url), "utf8"));
const base =
  process.env.SAKHA_RELEASE_BASE ??
  `https://github.com/Sakha-AI/Sakha/releases/download/v${version}/`;
const wheel = `agentos-${version}-py3-none-any.whl`;

const fail = (message) => {
  console.error(message);
  process.exit(1);
};

// Runs a command with inherited stdio; returns null when it is not on PATH.
const run = (cmd, args) => {
  const r = spawnSync(cmd, args, { stdio: "inherit" });
  return r.error?.code === "ENOENT" ? null : (r.status ?? 1);
};

const fetchBytes = async (name) => {
  const url = new URL(name, base);
  if (url.protocol === "file:") return readFileSync(url);
  const res = await fetch(url);
  if (!res.ok) fail(`Could not download ${url} (${res.status}).`);
  return Buffer.from(await res.arrayBuffer());
};

const args = process.argv.slice(2);
// An agentos already on PATH runs first, by design (docs/install.md); nothing is checked for it.
let status = run("agentos", args);
if (status === null) {
  if (spawnSync("uv", ["--version"]).error) {
    fail(
      "Sakha needs uv to install itself. Install uv from https://docs.astral.sh/uv/ " +
        "(curl -LsSf https://astral.sh/uv/install.sh | sh), then run this again.",
    );
  }
  if (!/^(https|file):\/\//.test(base)) fail("SAKHA_RELEASE_BASE must start with https:// or file://.");
  const bytes = await fetchBytes(wheel);
  const sums = (await fetchBytes("SHA256SUMS")).toString("utf8");
  const expected = sums
    .split("\n")
    .map((line) => line.trim().split(/\s+/))
    .find(([, name]) => name === wheel)?.[0];
  const actual = createHash("sha256").update(bytes).digest("hex");
  if (expected !== actual) fail(`SHA-256 of ${wheel} does not match SHA256SUMS. Nothing was installed.`);
  const path = join(mkdtempSync(join(tmpdir(), "sakha-")), wheel);
  writeFileSync(path, bytes);
  if (run("uv", ["tool", "install", path]) !== 0) fail("uv could not install Sakha.");
  status = run("agentos", args) ?? fail("agentos is not on PATH after install; run `uv tool update-shell`.");
}
process.exit(status);
