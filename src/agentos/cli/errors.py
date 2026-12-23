"""Errors every way of starting AgentOS can raise."""


class StartupError(Exception):
    """AgentOS cannot start. The message says why and is safe to print."""
