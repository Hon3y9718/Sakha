// RUN 5 on Linux, where srt blocks a denied read without reporting it: the runner reports it
// from the command's error lines. These run on every system; the sandbox tests check it live.
import assert from 'node:assert/strict';
import test from 'node:test';

import { deniedReads } from '../denials.mjs';

const RULES = {
  denyRead: ['/home/u', '/work/**/.env', '/work/*.pem'],
  allowRead: ['/home/u/project', '/work'],
};

test('RUN 5: a read that failed in the denied home folder is reported with its path', () => {
  const stderr = "cat: /home/u/.secret: No such file or directory\n";
  assert.deepEqual(deniedReads(stderr, '/work', RULES), ['deny file-read /home/u/.secret']);
});

test('RUN 5: a denied name inside an allowed folder is reported, a relative path found from the folder', () => {
  const stderr = "cat: 'app/.env': Permission denied\n";
  assert.deepEqual(deniedReads(stderr, '/work', RULES), ['deny file-read /work/app/.env']);
});

test('RUN 5: a missing file in a folder allowed inside the denied home is not reported', () => {
  assert.deepEqual(deniedReads('cat: /home/u/project/gone.txt: No such file or directory\n', '/work', RULES), []);
});

test('RUN 5: a denied path in a line that is not an error is not reported', () => {
  assert.deepEqual(deniedReads('note: /home/u/.secret\n', '/work', RULES), []);
});

test('RUN 5: a glob rule matches across folders but not a longer name', () => {
  const stderr = 'cat: /work/a/b/.env: Operation not permitted\ncat: /work/a/.envrc: No such file or directory\n';
  assert.deepEqual(deniedReads(stderr, '/work', RULES), ['deny file-read /work/a/b/.env']);
});

test('RUN 5: a rule matches from the root, and one star stays within a folder', () => {
  const stderr =
    'cat: /work/key.pem: Permission denied\n' +
    'cat: /work/a/key.pem: No such file or directory\n' +
    'cat: /other/home/u/x: No such file or directory\n';
  assert.deepEqual(deniedReads(stderr, '/work', RULES), ['deny file-read /work/key.pem']);
});
