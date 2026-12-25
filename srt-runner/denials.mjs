// On Linux srt blocks a denied read without reporting it, so the runner reports it from the
// command's own error lines: a failed path that the rules deny (the longest matching rule wins).
import path from 'node:path';

const FAILED = /No such file or directory|Permission denied|Operation not permitted/;

function pattern(rule) {
  const body = rule
    .split(/(\*\*|\*)/)
    .map((part) => (part === '**' ? '.*' : part === '*' ? '[^/]*' : part.replace(/[.+?^${}()|[\]\\]/g, '\\$&')))
    .join('');
  return new RegExp(`^${body}(?:/.*)?$`);
}

// How specific a matching rule is, so a folder allowed inside a denied one stays allowed.
function longest(target, rules) {
  return Math.max(0, ...rules.filter((rule) => pattern(rule).test(target)).map((rule) => rule.length));
}

/** The `deny file-read` lines for the denied paths that `stderr` says could not be opened. */
export function deniedReads(stderr, cwd, { denyRead, allowRead }) {
  const found = new Set();
  for (const line of stderr.split('\n')) {
    if (!FAILED.test(line)) continue;
    for (const part of line.split(': ')) {
      const name = part.replace(/^['"`]|['"`]$/g, '');
      const target = path.resolve(cwd, name);
      if (longest(target, denyRead) > longest(target, allowRead)) found.add(`deny file-read ${target}`);
    }
  }
  return [...found];
}
