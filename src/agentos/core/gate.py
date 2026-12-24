"""The permission gate: decides whether a tool call runs, needs approval, or is refused."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from agentos.core.config import PolicyConfig
from agentos.core.models import ToolCall
from agentos.core.tools import External, Refused, Risky, ToolRegistry


class GateRule(StrEnum):
    """Which rule of the gate decided a call; recorded in the audit log next to the reason."""

    UNKNOWN_TOOL = "unknown_tool"
    BAD_ARGUMENTS = "bad_arguments"
    UNTRUSTED_SERVER = "untrusted_server"
    RISK_CHECK_FAILED = "risk_check_failed"
    TOOL_REFUSED = "tool_refused"
    TOOL_RISKY = "tool_risky"
    MARKED_RISKY = "marked_risky"
    SAFE_TOOL = "safe_tool"


@dataclass(frozen=True, slots=True)
class Allow:
    """The call may run without asking."""

    reason: str = "safe tool"
    rule: GateRule = field(default=GateRule.SAFE_TOOL, compare=False)


@dataclass(frozen=True, slots=True)
class NeedsApproval:
    """The user must approve the call first."""

    reason: str
    rule: GateRule = field(default=GateRule.TOOL_RISKY, compare=False)


@dataclass(frozen=True, slots=True)
class Reject:
    """The call is refused."""

    reason: str
    rule: GateRule = field(default=GateRule.TOOL_REFUSED, compare=False)


type GateDecision = Allow | NeedsApproval | Reject


class PermissionGate:
    """Applies the user's policy to tool calls. Anything unknown or unclear needs approval."""

    def __init__(self, policy: PolicyConfig) -> None:
        self._policy = policy

    def decide(self, registry: ToolRegistry, call: ToolCall) -> GateDecision:
        """The decision for one call."""
        tool = registry.get(call.name)
        if tool is None:
            return Reject(f"unknown tool {call.name!r}", GateRule.UNKNOWN_TOOL)
        source = tool.source
        if isinstance(source, External) and source.server not in self._policy.trusted_external:
            # An outside tool's own risk claim is not consulted until the user trusts its server.
            return NeedsApproval(
                f"external server {source.server!r} is not trusted in config",
                GateRule.UNTRUSTED_SERVER,
            )
        try:
            risk = tool.assess(call.args)
        except Exception:  # noqa: BLE001 - whatever went wrong, the call must not run unasked
            return NeedsApproval("risk evaluation failed", GateRule.RISK_CHECK_FAILED)
        if isinstance(risk, Refused):
            return Reject(risk.reason, GateRule.TOOL_REFUSED)
        if isinstance(risk, Risky):
            return NeedsApproval(risk.reason, GateRule.TOOL_RISKY)
        if tool.name in self._policy.always_risky:
            return NeedsApproval("marked risky in config", GateRule.MARKED_RISKY)
        return Allow("safe tool", GateRule.SAFE_TOOL)
