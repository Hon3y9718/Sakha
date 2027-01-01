// The runner's network settings: unix sockets stay blocked unless it runs inside a container.
import assert from 'node:assert/strict';
import test from 'node:test';

import { networkConfig } from '../network.mjs';

test('DKR 5: outside a container only the listed domains are allowed and unix sockets stay blocked', () => {
  const config = networkConfig(['example.com'], {});
  assert.deepEqual(config.allowedDomains, ['example.com']);
  assert.equal(config.allowAllUnixSockets, undefined);
});

test('DKR 5: only the exact value 1 of AGENTOS_IN_CONTAINER allows unix sockets', () => {
  for (const value of ['0', '', 'true', 'yes']) {
    assert.equal(networkConfig([], { AGENTOS_IN_CONTAINER: value }).allowAllUnixSockets, undefined, value);
  }
  assert.equal(networkConfig([], { AGENTOS_IN_CONTAINER: '1' }).allowAllUnixSockets, true);
});

test('DKR 5: inside a container the allowed domains are unchanged', () => {
  const config = networkConfig(['a.org'], { AGENTOS_IN_CONTAINER: '1' });
  assert.deepEqual(config.allowedDomains, ['a.org']);
  assert.deepEqual(config.deniedDomains, []);
});
