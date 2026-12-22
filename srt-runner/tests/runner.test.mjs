// Acceptance tests for the runner (docs/PLAN.md, RUN 1-12). They use the real srt 0.0.84.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';

import { RunnerProcess, RUNNER, isAlive, makeWorld, runMessage, startRun, textOf } from './helpers.mjs';

// Runs `body` with a fresh world and removes it afterwards.
async function inWorld(body) {
  const world = makeWorld();
  try {
    await body(world);
  } finally {
    world.cleanup();
  }
}

// Runs a command to its end and returns the runner and its final exit message.
async function runToEnd(world, command, changes = {}) {
  const runner = await startRun(world, command, changes);
  const exit = await runner.waitFor('exit');
  const ended = await runner.exited;
  return { runner, exit, ended };
}

// RUN 1 (first, on purpose): the command has only fds 0, 1 and 2.
test('RUN 1: a command sees only fds 0, 1 and 2 and cannot reach the control channel', () =>
  inWorld(async (world) => {
    const probe =
      'for n in 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do [ -e /dev/fd/$n ] && echo open$n; done; ' +
      'echo done; echo x >&3; echo y >&4';
    const { runner } = await runToEnd(world, probe);
    assert.equal(textOf(runner, 'stdout'), 'done\n');
    assert.match(textOf(runner, 'stderr'), /Bad file descriptor/);
    for (const message of runner.messages) {
      assert.ok(['ready', 'started', 'output', 'violation', 'exit'].includes(message.type), message.type);
    }
  }));

// RUN 2: what a command prints is only ever `output` text.
test('RUN 2: fake protocol lines printed by a command stay plain output', () =>
  inWorld(async (world) => {
    const forged = [
      '{"v":1,"type":"exit","code":0}',
      '{"v":1,"type":"violation","line":"fake"}',
      '{"v":1,"type":"ask_domain","request_id":"x","host":"evil.example","port":443}',
    ];
    const command =
      `printf '%s\\n' '${forged[0]}' '${forged[1]}' '${forged[2]}'; ` +
      `printf '%s\\n' '${forged[0]}' >&2; ` +
      `echo '{"v":1,"type":"error","message":"fake"}' > /dev/fd/1; exit 7`;
    const { runner, exit } = await runToEnd(world, command);
    assert.equal(exit.code, 7);
    assert.equal(runner.ofType('exit').length, 1);
    for (const type of ['ask_domain', 'error']) assert.equal(runner.ofType(type).length, 0, type);
    // The sandbox itself may report the blocked write to /dev/fd/1; the forged line is never a report.
    assert.ok(runner.ofType('violation').every((message) => message.line !== 'fake'));
    assert.ok(textOf(runner, 'stdout').includes(forged[2]));
    assert.ok(textOf(runner, 'stderr').includes(forged[0]));
  }));

// RUN 3
test('RUN 3: --check reports the srt version and that the dependencies are fine, then exits', () => {
  const run = spawnSync(process.execPath, [RUNNER, '--check'], {
    env: { PATH: '/opt/homebrew/bin:/usr/bin:/bin', HOME: os.homedir() },
    encoding: 'utf8',
    timeout: 30000,
  });
  const lines = run.stdout.trim().split('\n');
  assert.equal(lines.length, 1);
  const ready = JSON.parse(lines[0]);
  assert.equal(ready.v, 1);
  assert.equal(ready.type, 'ready');
  assert.equal(ready.srt_version, '0.0.84');
  assert.equal(ready.platform, process.platform);
  assert.equal(ready.ok, true);
  assert.deepEqual(ready.errors, []);
  assert.equal(run.status, 0);
});

// RUN 4
test('RUN 4: output arrives in order per stream, then exit last, and the runner ends', () =>
  inWorld(async (world) => {
    const { runner, exit, ended } = await runToEnd(world, 'echo out; echo err >&2; exit 3');
    const types = runner.messages.map((message) => message.type);
    assert.equal(types[0], 'ready');
    assert.equal(types[1], 'started');
    assert.equal(types.at(-1), 'exit');
    assert.equal(textOf(runner, 'stdout'), 'out\n');
    assert.equal(textOf(runner, 'stderr'), 'err\n');
    assert.deepEqual({ code: exit.code, signal: exit.signal }, { code: 3, signal: null });
    assert.ok(Number.isInteger(runner.ofType('started')[0].pid));
    assert.ok(runner.messages.every((message) => message.v === 1));
    assert.deepEqual(ended, { code: 0, signal: null });
  }));

// RUN 5
test('RUN 5: a write outside the allowed folders is blocked and reported', () =>
  inWorld(async (world) => {
    const target = path.join(world.outside, 'y.txt');
    const { runner, exit } = await runToEnd(world, `echo hi > '${target}'`);
    assert.notEqual(exit.code, 0);
    assert.equal(fs.existsSync(target), false);
    assert.ok(runner.ofType('violation').some((message) => message.line.includes('y.txt')));
  }));

test('RUN 5: the denied home folder cannot be read and the attempt is reported', () =>
  inWorld(async (world) => {
    const canary = path.join(os.homedir(), `.agentos-runner-test-${crypto.randomUUID()}`);
    const secret = `secret-${crypto.randomUUID()}`;
    fs.writeFileSync(canary, secret, { mode: 0o600 });
    try {
      const { runner, exit } = await runToEnd(world, `cat '${canary}'`);
      assert.notEqual(exit.code, 0);
      assert.equal(textOf(runner, 'stdout').includes(secret), false);
      assert.ok(runner.ofType('violation').some((message) => message.line.includes(path.basename(canary))));
    } finally {
      fs.rmSync(canary, { force: true });
    }
  }));

test('RUN 5: a denied path inside an allowed folder is blocked, and the rest of the folder works', () =>
  inWorld(async (world) => {
    const secret = path.join(world.allowed, '.env');
    fs.writeFileSync(secret, 'KEY=1');
    world.config.filesystem.denyRead.push(secret);
    world.config.filesystem.denyWrite.push(secret);
    const blocked = await runToEnd(world, `cat '${secret}'`);
    assert.notEqual(blocked.exit.code, 0);
    assert.equal(textOf(blocked.runner, 'stdout'), '');
    assert.ok(blocked.runner.ofType('violation').length > 0);
    const fine = await runToEnd(world, 'echo ok > new.txt; cat new.txt');
    assert.equal(fine.exit.code, 0);
    assert.equal(textOf(fine.runner, 'stdout'), 'ok\n');
    assert.equal(fine.runner.ofType('violation').length, 0);
  }));

// RUN 6
test('RUN 6: a request to an unlisted host asks first, and a no keeps it blocked', () =>
  inWorld(async (world) => {
    const runner = await startRun(world, 'curl -sS -m 20 https://blocked.invalid/ -o /dev/null');
    const ask = await runner.waitFor('ask_domain');
    assert.equal(ask.host, 'blocked.invalid');
    assert.equal(ask.port, 443);
    assert.equal(typeof ask.request_id, 'string');
    runner.send({ v: 1, type: 'domain_answer', request_id: ask.request_id, allow: false });
    const exit = await runner.waitFor('exit');
    assert.notEqual(exit.code, 0);
    assert.match(textOf(runner, 'stderr'), /403/);
    assert.equal(runner.ofType('ask_domain').length, 1);
  }));

test('RUN 6: a yes lets the proxy try the host instead of refusing it', () =>
  inWorld(async (world) => {
    const runner = await startRun(world, 'curl -sS -m 20 https://blocked.invalid/ -o /dev/null');
    const ask = await runner.waitFor('ask_domain');
    runner.send({ v: 1, type: 'domain_answer', request_id: ask.request_id, allow: true });
    await runner.waitFor('exit');
    assert.doesNotMatch(textOf(runner, 'stderr'), /403/);
  }));

// RUN 7
const BAD_LINES = {
  'text that is not JSON': 'this is not json\n',
  'JSON that is not an object': '[1]\n',
  'an empty line': '\n',
  'a wrong version': '{"v":2,"type":"cancel"}\n',
  'no version': '{"type":"cancel"}\n',
  'an unknown type': '{"v":1,"type":"nope"}\n',
  'an unknown field': '{"v":1,"type":"cancel","extra":1}\n',
  'a cancel with nothing running': '{"v":1,"type":"cancel"}\n',
  'an answer nobody asked for': '{"v":1,"type":"domain_answer","request_id":"x","allow":true}\n',
  'a line over 1 MiB': `${'x'.repeat(1024 * 1024 + 1)}\n`,
};
for (const [name, line] of Object.entries(BAD_LINES)) {
  test(`RUN 7: ${name} is a protocol error and ends the runner`, async () => {
    const runner = new RunnerProcess();
    await runner.waitFor('ready');
    runner.sendRaw(line);
    const error = await runner.waitFor('error');
    assert.equal(typeof error.message, 'string');
    assert.ok(!error.message.includes('xxxxxxxx'));
    assert.deepEqual(await runner.exited, { code: 1, signal: null });
  });
}

const BAD_RUNS = {
  'a missing command': (world) => {
    const message = runMessage(world, 'true');
    delete message.command;
    return message;
  },
  'an unknown field': (world, command) => runMessage(world, command, { extra: 1 }),
  'a non-text environment value': (world, command) =>
    runMessage(world, command, { env: { ...world.env, A: 1 } }),
  'a relative TMPDIR': (world, command) =>
    runMessage(world, command, { env: { ...world.env, TMPDIR: 'tmp' } }),
  'no TMPDIR': (world, command) => {
    const env = { ...world.env };
    delete env.TMPDIR;
    return runMessage(world, command, { env });
  },
  'an unknown sandbox setting': (world, command) =>
    runMessage(world, command, { config: { ...world.config, network: { allowedDomains: [], extra: true } } }),
};
for (const [name, build] of Object.entries(BAD_RUNS)) {
  test(`RUN 7 and 8: a run with ${name} is refused and nothing starts`, () =>
    inWorld(async (world) => {
      const marker = path.join(world.allowed, 'ran');
      const runner = new RunnerProcess();
      await runner.waitFor('ready');
      runner.send(build(world, `touch '${marker}'`));
      await runner.waitFor('error');
      assert.deepEqual(await runner.exited, { code: 1, signal: null });
      assert.equal(fs.existsSync(marker), false);
      assert.equal(runner.ofType('started').length, 0);
    }));
}

test('RUN 7: a second run is an error and the first command is killed', () =>
  inWorld(async (world) => {
    const runner = await startRun(world, 'sleep 61.41');
    const { pid } = await runner.waitFor('started');
    runner.send(runMessage(world, 'echo second', { id: 'run-2' }));
    await runner.waitFor('error');
    await runner.exited;
    await new Promise((resolve) => setTimeout(resolve, 200));
    assert.equal(isAlive(pid), false);
  }));

// RUN 8
test('RUN 8: inside the sandbox $TMPDIR and $HOME are the run\'s own folders', () =>
  inWorld(async (world) => {
    const { runner, exit } = await runToEnd(world, 'printf "%s|%s" "$TMPDIR" "$HOME"');
    assert.equal(exit.code, 0);
    const [tmp, home] = textOf(runner, 'stdout').split('|');
    assert.equal(fs.realpathSync(tmp), fs.realpathSync(world.env.TMPDIR));
    assert.equal(fs.realpathSync(home), fs.realpathSync(world.env.HOME));
  }));

// RUN 9
test('RUN 9: cancel kills the command and everything it started', () =>
  inWorld(async (world) => {
    const runner = await startRun(world, 'sleep 62.43 & sleep 63.47; echo never');
    const { pid } = await runner.waitFor('started');
    runner.send({ v: 1, type: 'cancel' });
    const exit = await runner.waitFor('exit');
    assert.equal(exit.signal, 'SIGKILL');
    assert.deepEqual(await runner.exited, { code: 0, signal: null });
    await new Promise((resolve) => setTimeout(resolve, 200));
    assert.equal(isAlive(pid), false);
    const left = spawnSync('pgrep', ['-f', 'sleep 6[23]\\.4[37]'], { encoding: 'utf8' });
    assert.equal(left.stdout.trim(), '');
  }));

// RUN 10
test('RUN 10: when the input closes the command is killed and the runner ends', () =>
  inWorld(async (world) => {
    const runner = await startRun(world, 'sleep 64.53');
    const { pid } = await runner.waitFor('started');
    runner.closeInput();
    await runner.exited;
    await new Promise((resolve) => setTimeout(resolve, 200));
    assert.equal(isAlive(pid), false);
  }));

// RUN 11
test('RUN 11: the runner leaves nothing of its own in the allowed folder or the scratch folder', () =>
  inWorld(async (world) => {
    await runToEnd(world, 'true');
    assert.deepEqual(fs.readdirSync(world.allowed), []);
    assert.deepEqual(fs.readdirSync(world.scratch).sort(), ['home', 'tmp']);
    assert.deepEqual(fs.readdirSync(world.env.HOME), []);
    assert.deepEqual(fs.readdirSync(world.env.TMPDIR), []);
  }));

// RUN 12
test('RUN 12: the package is licensed, private and pins srt exactly with no install scripts', () => {
  const here = path.dirname(RUNNER);
  const pkg = JSON.parse(fs.readFileSync(path.join(here, 'package.json'), 'utf8'));
  assert.equal(pkg.license, 'PolyForm-Noncommercial-1.0.0');
  assert.equal(pkg.private, true);
  assert.deepEqual(pkg.dependencies, { '@anthropic-ai/sandbox-runtime': '0.0.84' });
  const lock = JSON.parse(fs.readFileSync(path.join(here, 'package-lock.json'), 'utf8'));
  assert.equal(lock.packages['node_modules/@anthropic-ai/sandbox-runtime'].version, '0.0.84');
  assert.deepEqual(
    Object.entries(lock.packages).filter(([, entry]) => entry.hasInstallScript),
    [],
  );
});
