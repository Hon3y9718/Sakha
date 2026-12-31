// Runs one shell command, or keeps one program running, for AgentOS inside srt's sandbox.
// AgentOS talks to this process over its own stdin and stdout, one JSON object per line
// (see protocol.mjs). The program gets fresh pipes and nothing else, so nothing it prints
// can be read as a protocol line: its output only ever travels inside `output` and `line` messages.
import { spawn, spawnSync } from 'node:child_process';
import crypto from 'node:crypto';
import fs from 'node:fs';
import { StringDecoder } from 'node:string_decoder';

import { SandboxManager } from '@anthropic-ai/sandbox-runtime';

import { deniedReads } from './denials.mjs';
import { networkConfig } from './network.mjs';
import { MAX_LINE_BYTES, MAX_PROGRAM_LINE_BYTES, ProtocolError, VERSION, parseMessage } from './protocol.mjs';

const VIOLATION_WAIT_MS = 300; // the macOS log reports a violation a moment after it happens
const MAX_VIOLATIONS = 50;
const KEPT_STDERR_CHARS = 256 * 1024; // enough error lines to find denied reads on Linux
const MAX_LINE_CHARS = 500;
const CHUNK_CHARS = 32 * 1024;
// macOS tools ask for this harmless value as they start; reporting it would put a false
// "blocked" line in every result. Only this exact line is dropped.
const STARTUP_NOISE = /^\S+\(\d+\) deny\(\d+\) sysctl-read kern\.iossupportversion$/;

const srtVersion = JSON.parse(
  fs.readFileSync(new URL('../package.json', import.meta.resolve('@anthropic-ai/sandbox-runtime')), 'utf8'),
).version;

process.stdout.on('error', () => {}); // AgentOS may already be gone

function send(message, then) {
  process.stdout.write(`${JSON.stringify({ v: VERSION, ...message })}\n`, then);
}

// Quotes one argument so a shell passes it on unchanged.
const quote = (argument) => `'${argument.replaceAll("'", "'\\''")}'`;

function finish(code) {
  process.stdout.write('', () => process.exit(code));
}

function ready() {
  const dependencies = SandboxManager.checkDependencies();
  const errors = [...dependencies.errors];
  if (!SandboxManager.isSupportedPlatform()) errors.push(`${process.platform} is not supported`);
  send({
    type: 'ready',
    srt_version: srtVersion,
    platform: process.platform,
    ok: errors.length === 0,
    errors,
    warnings: [...dependencies.warnings],
  });
  return errors.length === 0;
}

if (process.argv.includes('--check')) {
  const ok = ready();
  finish(ok ? 0 : 1);
} else {
  main();
}

function main() {
  let child = null;
  let state = 'waiting'; // waiting for a run, then running
  let session = false; // a program kept running, with its own stdin and stdout lines
  let stderrText = ''; // the end of what the command wrote to stderr
  const pending = new Map(); // request id -> resolve of the ask callback

  function killCommand() {
    for (const resolve of pending.values()) resolve(false);
    pending.clear();
    if (child?.pid !== undefined) {
      try {
        process.kill(-child.pid, 'SIGKILL'); // the command's own process group
      } catch {
        // already gone
      }
    }
  }

  function fail(message) {
    killCommand();
    send({ type: 'error', message: String(message).slice(0, MAX_LINE_CHARS) }, () => process.exit(1));
  }

  if (!ready()) {
    finish(1);
    return;
  }

  async function start(run) {
    state = 'running';
    session = run.type === 'session';
    const command = session ? run.argv.map(quote).join(' ') : run.command;
    process.env.CLAUDE_CODE_TMPDIR = run.env.TMPDIR; // srt otherwise picks its own TMPDIR
    const config = {
      filesystem: run.config.filesystem,
      network: networkConfig(run.config.network.allowedDomains, process.env),
    };
    const ask = ({ host, port }) =>
      new Promise((resolve) => {
        const requestId = crypto.randomUUID();
        pending.set(requestId, resolve);
        send({ type: 'ask_domain', request_id: requestId, host, port: port ?? null });
      });
    await SandboxManager.initialize(config, ask, true);

    const probe = await SandboxManager.wrapWithSandbox('printf %s "$TMPDIR"', undefined, undefined, undefined, {
      commandId: `${run.id}-tmpdir`,
    });
    const seen = spawnSync(probe, { shell: true, cwd: run.cwd, env: run.env, encoding: 'utf8' });
    const expected = fs.realpathSync(run.env.TMPDIR);
    if (seen.status !== 0 || fs.realpathSync(seen.stdout.trim()) !== expected) {
      throw new Error('the sandbox did not use the run\'s TMPDIR');
    }

    const wrapped = await SandboxManager.wrapWithSandbox(command, undefined, undefined, undefined, {
      commandId: run.id,
      commandText: command,
    });
    if (state !== 'running') return; // the input ended or broke while the sandbox was starting
    child = spawn(wrapped, {
      shell: true,
      cwd: run.cwd,
      env: run.env,
      stdio: [session ? 'pipe' : 'ignore', 'pipe', 'pipe'],
      detached: true,
    });
    child.on('error', (error) => fail(`could not start the command: ${error.code ?? 'error'}`));
    send({ type: 'started', pid: child.pid });
    if (session) {
      child.stdin.on('error', () => {}); // the program may close its input first
      forwardLines(child.stdout);
      forward(child.stderr, 'stderr');
    } else {
      for (const stream of ['stdout', 'stderr']) forward(child[stream], stream);
    }
    child.on('close', (code, signal) => ended(code, signal, run));
  }

  // Writes one message, pausing the command's output while the pipe to AgentOS is full.
  function sendFlowing(message) {
    const flowing = process.stdout.write(`${JSON.stringify({ v: VERSION, ...message })}\n`);
    if (!flowing) {
      child.stdout.pause();
      child.stderr.pause();
      process.stdout.once('drain', () => {
        child.stdout.resume();
        child.stderr.resume();
      });
    }
  }

  function forward(source, stream) {
    const decoder = new StringDecoder('utf8');
    const emit = (text) => {
      for (let at = 0; at < text.length; at += CHUNK_CHARS) {
        sendFlowing({ type: 'output', stream, text: text.slice(at, at + CHUNK_CHARS) });
      }
    };
    const keep = (text) => {
      if (stream === 'stderr') stderrText = (stderrText + text).slice(-KEPT_STDERR_CHARS);
      emit(text);
    };
    source.on('data', (chunk) => keep(decoder.write(chunk)));
    source.on('end', () => keep(decoder.end()));
  }

  // The program's stdout, one `line` message per line, at most MAX_PROGRAM_LINE_BYTES each.
  function forwardLines(source) {
    let held = Buffer.alloc(0);
    source.on('data', (chunk) => {
      held = Buffer.concat([held, chunk]);
      for (;;) {
        const at = held.indexOf(0x0a);
        if (at < 0) break;
        if (at > MAX_PROGRAM_LINE_BYTES) return fail('the program wrote a line that is too long');
        sendFlowing({ type: 'line', text: held.subarray(0, at).toString('utf8') });
        held = held.subarray(at + 1);
      }
      if (held.length > MAX_PROGRAM_LINE_BYTES) fail('the program wrote a line that is too long');
    });
    source.on('end', () => {
      if (held.length > 0) sendFlowing({ type: 'line', text: held.toString('utf8') });
    });
  }

  function ended(code, signal, run) {
    setTimeout(async () => {
      const reported = SandboxManager.getSandboxViolationStore()
        .getViolations()
        .map((violation) => violation.line);
      if (process.platform === 'linux') reported.push(...deniedReads(stderrText, run.cwd, run.config.filesystem));
      const lines = reported
        .map((line) => line.replace(/[\u0000-\u001f\u007f]/g, ' ').slice(0, MAX_LINE_CHARS))
        .filter((line) => !STARTUP_NOISE.test(line));
      for (const line of [...new Set(lines)].slice(0, MAX_VIOLATIONS)) send({ type: 'violation', line });
      send({ type: 'exit', code, signal });
      SandboxManager.cleanupAfterCommand();
      await SandboxManager.reset();
      finish(0);
    }, VIOLATION_WAIT_MS);
  }

  function handle(message) {
    switch (message.type) {
      case 'run':
      case 'session':
        if (state !== 'waiting') throw new ProtocolError('a run has already been started');
        start(message).catch((error) => fail(error.message));
        return;
      case 'cancel':
        if (state !== 'running') throw new ProtocolError('there is no command to cancel');
        killCommand();
        return;
      case 'input':
        if (!session || child === null) throw new ProtocolError('there is no program to write to');
        child.stdin.write(`${message.text}\n`);
        return;
      case 'stop':
        if (!session || child === null) throw new ProtocolError('there is no program to stop');
        child.stdin.end(); // the usual way to ask a program to finish; AgentOS kills it after a grace
        return;
      case 'domain_answer': {
        const resolve = pending.get(message.request_id);
        if (resolve === undefined) throw new ProtocolError('no such domain question');
        pending.delete(message.request_id);
        resolve(message.allow);
        return;
      }
    }
  }

  // Lines from AgentOS: at most MAX_LINE_BYTES each, parsed strictly.
  let held = Buffer.alloc(0);
  process.stdin.on('data', (chunk) => {
    held = Buffer.concat([held, chunk]);
    try {
      for (;;) {
        const at = held.indexOf(0x0a);
        if (at < 0) {
          if (held.length > MAX_LINE_BYTES) throw new ProtocolError('a line is too long');
          return;
        }
        if (at > MAX_LINE_BYTES) throw new ProtocolError('a line is too long');
        const line = held.subarray(0, at).toString('utf8');
        held = held.subarray(at + 1);
        handle(parseMessage(line));
      }
    } catch (error) {
      fail(error instanceof ProtocolError ? error.message : 'internal error');
    }
  });
  process.stdin.on('end', () => {
    if (state === 'waiting') finish(0);
    else killCommand();
  });
  for (const signal of ['SIGINT', 'SIGTERM']) process.on(signal, () => fail(`stopped by ${signal}`));
  process.on('uncaughtException', (error) => fail(`runner failure: ${error.message}`));
}
