// The runner's side of the protocol: strict checks of every line AgentOS sends.
// Error messages never repeat what was received.

export const VERSION = 1;
export const MAX_LINE_BYTES = 1024 * 1024;
export const MAX_PROGRAM_LINE_BYTES = 1024 * 1024; // longest line a session program may write

export class ProtocolError extends Error {}

const isObject = (value) => typeof value === 'object' && value !== null && !Array.isArray(value);
const isText = (value) => typeof value === 'string' && value.length > 0 && !value.includes('\0');
const isTexts = (value) => Array.isArray(value) && value.every(isText);
const isAbsolute = (value) => isText(value) && value.startsWith('/');

function only(object, keys, what) {
  const found = Object.keys(object).sort().join(',');
  if (found !== [...keys].sort().join(',')) throw new ProtocolError(`${what} has missing or unknown fields`);
}

function checkConfig(config) {
  if (!isObject(config)) throw new ProtocolError('config must be an object');
  only(config, ['filesystem', 'network'], 'config');
  const { filesystem, network } = config;
  if (!isObject(filesystem) || !isObject(network)) throw new ProtocolError('config is malformed');
  only(filesystem, ['denyRead', 'allowRead', 'allowWrite', 'denyWrite'], 'config.filesystem');
  only(network, ['allowedDomains'], 'config.network');
  for (const list of [...Object.values(filesystem), network.allowedDomains]) {
    if (!isTexts(list)) throw new ProtocolError('config lists must hold non-empty text');
  }
}

function checkEnv(env) {
  if (!isObject(env)) throw new ProtocolError('env must be an object');
  for (const [name, value] of Object.entries(env)) {
    if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(name) || typeof value !== 'string' || value.includes('\0')) {
      throw new ProtocolError('env must map variable names to text');
    }
  }
  if (!isAbsolute(env.TMPDIR)) throw new ProtocolError('env must give an absolute TMPDIR');
}

function checkSandbox(message) {
  if (!isText(message.id) || !isAbsolute(message.cwd)) throw new ProtocolError(`${message.type} is malformed`);
  checkEnv(message.env);
  checkConfig(message.config);
}

/** Parses one line from AgentOS into a message, or throws a ProtocolError. */
export function parseMessage(line) {
  let message;
  try {
    message = JSON.parse(line);
  } catch {
    throw new ProtocolError('the line is not valid JSON');
  }
  if (!isObject(message)) throw new ProtocolError('a message must be a JSON object');
  if (message.v !== VERSION) throw new ProtocolError('unsupported protocol version');
  switch (message.type) {
    case 'cancel':
      only(message, ['v', 'type'], 'cancel');
      return message;
    case 'domain_answer':
      only(message, ['v', 'type', 'request_id', 'allow'], 'domain_answer');
      if (!isText(message.request_id) || typeof message.allow !== 'boolean') {
        throw new ProtocolError('domain_answer is malformed');
      }
      return message;
    case 'run':
      only(message, ['v', 'type', 'id', 'command', 'cwd', 'env', 'config'], 'run');
      if (!isText(message.command)) throw new ProtocolError('run is malformed');
      checkSandbox(message);
      return message;
    case 'session':
      only(message, ['v', 'type', 'id', 'argv', 'cwd', 'env', 'config'], 'session');
      if (!isTexts(message.argv) || message.argv.length === 0) throw new ProtocolError('session is malformed');
      checkSandbox(message);
      return message;
    case 'input':
      only(message, ['v', 'type', 'text'], 'input');
      if (!isText(message.text) || message.text.includes('\n')) throw new ProtocolError('input is malformed');
      return message;
    case 'stop':
      only(message, ['v', 'type'], 'stop');
      return message;
    default:
      throw new ProtocolError('unknown message type');
  }
}
