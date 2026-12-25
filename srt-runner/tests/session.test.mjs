// Acceptance tests for a program kept running in the sandbox (docs/PLAN.md, CONN 7 and 10).
// They use the real srt 0.0.84 and need no network.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';

import { RunnerProcess, isAlive, makeWorld, textOf } from './helpers.mjs';

async function inWorld(body) {
  const world = makeWorld();
  try {
    await body(world);
  } finally {
    world.cleanup();
  }
}

function sessionMessage(world, argv, changes = {}) {
  return {
    v: 1,
    type: 'session',
    id: 'session-1',
    argv,
    cwd: world.allowed,
    env: world.env,
    config: world.config,
    ...changes,
  };
}

async function startSession(world, argv) {
  const runner = new RunnerProcess();
  await runner.waitFor('ready');
  runner.send(sessionMessage(world, argv));
  await runner.waitFor('started');
  return runner;
}

async function waitForLines(runner, count) {
  const deadline = Date.now() + 20000;
  while (runner.ofType('line').length < count) {
    if (runner.closed || Date.now() > deadline) throw new Error('the lines did not arrive');
    await new Promise((resolve) => setTimeout(resolve, 20));
  }
  return runner.ofType('line').map((message) => message.text);
}

const pgrep = (pattern) => spawnSync('pgrep', ['-f', pattern], { encoding: 'utf8' }).stdout.trim();

test('CONN 7: lines sent to the program come back as its stdout lines in order, apart from its stderr', () =>
  inWorld(async (world) => {
    const script = 'echo ready-err >&2; while read l; do echo "got:$l"; done';
    const runner = await startSession(world, ['/bin/sh', '-c', script]);
    for (const text of ['one', 'two "quoted"', 'three']) runner.send({ v: 1, type: 'input', text });
    assert.deepEqual(await waitForLines(runner, 3), ['got:one', 'got:two "quoted"', 'got:three']);
    assert.equal(textOf(runner, 'stderr'), 'ready-err\n');
    assert.equal(textOf(runner, 'stdout'), '');
    runner.closeInput();
    await runner.exited;
  }));

test('CONN 7: the argument list is run as given, never as a shell line', () =>
  inWorld(async (world) => {
    const marker = path.join(world.allowed, 'injected');
    const text = `a b; touch ${marker}; $HOME 'x'`;
    const runner = await startSession(world, ['/bin/echo', text]);
    assert.deepEqual(await waitForLines(runner, 1), [text]);
    assert.equal(fs.existsSync(marker), false);
    assert.equal((await runner.waitFor('exit')).code, 0);
    await runner.exited;
  }));

test('CONN 7: a write outside the allowed folders is denied while the program keeps running', () =>
  inWorld(async (world) => {
    const target = path.join(world.outside, 'y.txt');
    const runner = await startSession(world, ['/bin/sh', '-c', `echo hi > '${target}'; echo after; cat`]);
    assert.deepEqual(await waitForLines(runner, 1), ['after']);
    assert.equal(fs.existsSync(target), false);
    runner.closeInput();
    await runner.exited;
  }));

test('CONN 7: a stop closes the program\'s input so it can finish by itself, then the runner reports the exit and ends', () =>
  inWorld(async (world) => {
    const runner = await startSession(world, ['/bin/sh', '-c', 'while read l; do :; done; echo bye']);
    runner.send({ v: 1, type: 'stop' });
    assert.deepEqual(await waitForLines(runner, 1), ['bye']);
    assert.equal((await runner.waitFor('exit')).code, 0);
    assert.deepEqual(await runner.exited, { code: 0, signal: null });
  }));

test('CONN 7: when the input closes the program and everything it started are killed', () =>
  inWorld(async (world) => {
    const runner = await startSession(world, ['/bin/sh', '-c', 'sleep 71.31 & sleep 72.37; cat']);
    const { pid } = runner.ofType('started')[0];
    runner.closeInput();
    await runner.exited;
    await new Promise((resolve) => setTimeout(resolve, 200));
    assert.equal(isAlive(pid), false);
    assert.equal(pgrep('sleep 7[12]\\.3[17]'), '');
  }));

test('CONN 10: a line over the limit from the program ends the session with an error and kills it', () =>
  inWorld(async (world) => {
    const script = 'sleep 73.41 & head -c 1100000 /dev/zero | tr "\\0" x; wait';
    const runner = await startSession(world, ['/bin/sh', '-c', script]);
    assert.match((await runner.waitFor('error')).message, /too long/);
    await runner.exited;
    assert.equal(runner.ofType('line').length, 0);
    assert.equal(pgrep('sleep 73\\.41'), '');
  }));

test('CONN 7: input with no session running is a protocol error', async () => {
  const runner = new RunnerProcess();
  await runner.waitFor('ready');
  runner.send({ v: 1, type: 'input', text: 'hello' });
  assert.match((await runner.waitFor('error')).message, /no program/);
  await runner.exited;
});

for (const [name, changes] of [
  ['an empty argument list', { argv: [] }],
  ['a relative working folder', { cwd: 'relative' }],
  ['a shell line instead of a list', { argv: 'ls -l' }],
]) {
  test(`CONN 7: a session with ${name} is refused and nothing starts`, () =>
    inWorld(async (world) => {
      const runner = new RunnerProcess();
      await runner.waitFor('ready');
      runner.send(sessionMessage(world, ['/bin/cat'], changes));
      await runner.waitFor('error');
      await runner.exited;
      assert.equal(runner.ofType('started').length, 0);
    }));
}

test('CONN 7: a refused session never repeats the secret values it was given', () =>
  inWorld(async (world) => {
    const secret = 'sk-live-0123456789';
    const runner = new RunnerProcess();
    await runner.waitFor('ready');
    runner.send(sessionMessage(world, ['/bin/cat'], { env: { ...world.env, 'BAD NAME': secret, API_TOKEN: secret } }));
    await runner.waitFor('error');
    await runner.exited;
    assert.ok(!JSON.stringify(runner.messages).includes(secret));
    assert.equal(runner.ofType('started').length, 0);
  }));
