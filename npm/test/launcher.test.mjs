import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { chmodSync, mkdtempSync, readFileSync, writeFileSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const launcher = join(here, "..", "bin", "sakha.mjs");
const { version } = JSON.parse(readFileSync(join(here, "..", "package.json"), "utf8"));
const wheelName = `agentos-${version}-py3-none-any.whl`;

const tmp = () => mkdtempSync(join(tmpdir(), "sakha-test-"));

function script(dir, name, body) {
  const path = join(dir, name);
  writeFileSync(path, `#!/bin/sh\n${body}\n`);
  chmodSync(path, 0o755);
}

// A release folder with a wheel and SHA256SUMS; `listed` is the content the sums describe.
function release(content, listed = content) {
  const dir = tmp();
  writeFileSync(join(dir, wheelName), content);
  const sum = createHash("sha256").update(listed).digest("hex");
  writeFileSync(join(dir, "SHA256SUMS"), `${sum}  ${wheelName}\n`);
  return pathToFileURL(dir).href + "/";
}

// fake uv records its calls and "installs" a fake agentos next to itself.
function fakeBin({ withAgentos = false, withUv = false } = {}) {
  const bin = tmp();
  const calls = join(bin, "calls.txt");
  if (withAgentos) script(bin, "agentos", 'echo "agentos ran: $*"; exit 7');
  if (withUv) {
    script(
      bin,
      "uv",
      `echo "$*" >> "${calls}"\n` +
        `if [ "$1" = tool ]; then printf '#!/bin/sh\\necho installed agentos\\n' > "${bin}/agentos"; /bin/chmod +x "${bin}/agentos"; fi`,
    );
  }
  return { bin, calls };
}

function run(bin, base, args = []) {
  return spawnSync(process.execPath, [launcher, ...args], {
    env: { PATH: bin, SAKHA_RELEASE_BASE: base ?? "" },
    encoding: "utf8",
  });
}

test("agentos on PATH is run first with the user's arguments and exit code", () => {
  const { bin, calls } = fakeBin({ withAgentos: true, withUv: true });
  const r = run(bin, release(Buffer.from("w")), ["chat", "--x"]);
  assert.equal(r.status, 7);
  assert.match(r.stdout, /agentos ran: chat --x/);
  assert.equal(existsSync(calls), false);
});

test("a wheel that differs from SHA256SUMS is refused and uv installs nothing", () => {
  const { bin, calls } = fakeBin({ withUv: true });
  const r = run(bin, release(Buffer.from("tampered"), Buffer.from("original")));
  assert.notEqual(r.status, 0);
  assert.match(r.stderr, /SHA-256/);
  const log = existsSync(calls) ? readFileSync(calls, "utf8") : "";
  assert.doesNotMatch(log, /tool install/);
  assert.equal(existsSync(join(bin, "agentos")), false);
});

test("a good release is installed with uv and then run", () => {
  const { bin, calls } = fakeBin({ withUv: true });
  const r = run(bin, release(Buffer.from("good wheel")));
  assert.equal(r.status, 0, r.stderr);
  assert.match(readFileSync(calls, "utf8"), new RegExp(`tool install .*${wheelName}`));
  assert.match(r.stdout, /installed agentos/);
});

test("with neither agentos nor uv it explains how to install uv and fails", () => {
  const { bin } = fakeBin();
  const r = run(bin, release(Buffer.from("w")));
  assert.equal(r.status, 1);
  assert.match(r.stderr, /uv/);
  assert.match(r.stderr, /astral\.sh/);
});

test("a release base that is not https or file is refused and nothing is downloaded or installed", () => {
  const { bin, calls } = fakeBin({ withUv: true });
  for (const base of ["http://example.com/r/", "ftp://example.com/r/", "example.com/r/"]) {
    const r = run(bin, base);
    assert.equal(r.status, 1, base);
    assert.match(r.stderr, /https:\/\/ or file:\/\//, base);
  }
  const log = existsSync(calls) ? readFileSync(calls, "utf8") : "";
  assert.doesNotMatch(log, /tool install/);
  assert.equal(existsSync(join(bin, "agentos")), false);
});
