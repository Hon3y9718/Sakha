// Test helpers: start the runner, speak its protocol, and build a throwaway world.
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

export const RUNNER = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'runner.mjs');
const SCRUBBED_PATH = '/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin';

export class RunnerProcess {
  constructor(args = []) {
    this.messages = [];
    this.rawLines = [];
    this.stderr = '';
    this.closed = false;
    this._buffer = '';
    this.child = spawn(process.execPath, [RUNNER, ...args], {
      stdio: ['pipe', 'pipe', 'pipe'],
      env: { PATH: SCRUBBED_PATH, HOME: os.homedir(), LANG: 'en_US.UTF-8' },
    });
    this.child.stdin.on('error', () => {});
    this.child.stderr.on('data', (chunk) => {
      this.stderr += chunk.toString();
    });
    this.child.stdout.on('data', (chunk) => {
      this._buffer += chunk.toString();
      let at;
      while ((at = this._buffer.indexOf('\n')) >= 0) {
        const line = this._buffer.slice(0, at);
        this._buffer = this._buffer.slice(at + 1);
        this.rawLines.push(line);
        try {
          this.messages.push(JSON.parse(line));
        } catch {
          this.messages.push({ type: 'unparseable', line });
        }
      }
    });
    this.exited = new Promise((resolve) => {
      this.child.on('close', (code, signal) => {
        this.closed = true;
        resolve({ code, signal });
      });
    });
  }

  send(message) {
    this.child.stdin.write(`${JSON.stringify(message)}\n`);
  }

  sendRaw(text) {
    this.child.stdin.write(text);
  }

  closeInput() {
    this.child.stdin.end();
  }

  ofType(type) {
    return this.messages.filter((message) => message.type === type);
  }

  // Resolves with the first message of this type, or rejects if the runner ends first.
  async waitFor(type, ms = 30000) {
    const deadline = Date.now() + ms;
    for (;;) {
      const found = this.messages.find((message) => message.type === type);
      if (found) return found;
      if (this.closed) throw new Error(`the runner ended without sending ${type}`);
      if (Date.now() > deadline) throw new Error(`no ${type} message within ${ms} ms`);
      await new Promise((resolve) => setTimeout(resolve, 20));
    }
  }

  kill() {
    this.child.kill('SIGKILL');
  }
}

export function makeWorld() {
  const root = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'runner-test-')));
  const allowed = path.join(root, 'allowed');
  const outside = path.join(root, 'outside');
  const scratch = path.join(root, 'scratch');
  for (const folder of [allowed, outside, path.join(scratch, 'home'), path.join(scratch, 'tmp')]) {
    fs.mkdirSync(folder, { recursive: true, mode: 0o700 });
  }
  const env = {
    PATH: SCRUBBED_PATH,
    HOME: path.join(scratch, 'home'),
    LANG: 'en_US.UTF-8',
    TMPDIR: path.join(scratch, 'tmp'),
  };
  const config = {
    filesystem: {
      denyRead: [fs.realpathSync(os.homedir())],
      allowRead: [allowed, scratch],
      allowWrite: [allowed, scratch],
      denyWrite: [],
    },
    network: { allowedDomains: [] },
  };
  return {
    root,
    allowed,
    outside,
    scratch,
    env,
    config,
    cleanup: () => fs.rmSync(root, { recursive: true, force: true }),
  };
}

export function runMessage(world, command, changes = {}) {
  return {
    v: 1,
    type: 'run',
    id: 'run-1',
    command,
    cwd: world.allowed,
    env: world.env,
    config: world.config,
    ...changes,
  };
}

// Starts the runner, waits for `ready`, sends the run, and returns the runner.
export async function startRun(world, command, changes = {}) {
  const runner = new RunnerProcess();
  await runner.waitFor('ready');
  runner.send(runMessage(world, command, changes));
  return runner;
}

export function textOf(runner, stream) {
  return runner
    .ofType('output')
    .filter((message) => message.stream === stream)
    .map((message) => message.text)
    .join('');
}

export function isAlive(pid) {
  try {
    process.kill(pid, 0);
    return true;
  } catch {
    return false;
  }
}
