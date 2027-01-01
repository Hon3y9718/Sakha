// The network part of srt's config. Inside the AgentOS container the sandbox cannot use srt's
// unix-socket filter (it needs CAP_SYS_ADMIN), so unix sockets are allowed there only; they
// reach nothing outside the container, which has no Docker socket.
export function networkConfig(allowedDomains, env) {
  const config = { allowedDomains, deniedDomains: [] };
  if (env.AGENTOS_IN_CONTAINER === '1') config.allowAllUnixSockets = true;
  return config;
}
