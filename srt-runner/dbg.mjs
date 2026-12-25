import { makeWorld, startRun } from './tests/helpers.mjs';
const w = makeWorld();
const r = await startRun(w, 'echo hi');
await new Promise((x) => setTimeout(x, 5000));
console.log(JSON.stringify(r.messages), 'STDERR:', r.stderr);
r.kill();
