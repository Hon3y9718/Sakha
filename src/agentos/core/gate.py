"""The permission gate: decides whether a tool call runs, needs approval, or is refused."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from agentos.core.config import PolicyConfig
from agentos.core.models import ToolCall
from agentos.core.tools import External, Refused, Risky, ToolRegistry


@dataclass(frozen=True, slots=True)
class Allow:
    """The call may run without asking."""


@dataclass(frozen=True, slots=True)
class NeedsApproval:
    """The user must approve the call first."""

    reason: str


@dataclass(frozen=True, slots=True)
class Reject:
    """The call is refused."""

    reason: str


@dataclass(frozen=True, slots=True)
class NeedsGrant:
    """The call names a folder outside every grant: its resolved path, and whether it writes."""

    path: str
    write: bool


type GateDecision = Allow | NeedsApproval | NeedsGrant | Reject


class GrantProbe(Protocol):
    """Resolves the paths a call names (outside core, it touches the disk) and compares them."""

    def outside(self, call: ToolCall) -> NeedsGrant | None:
        """What a grant would have to cover for this call, or None if no grant is missing."""
        ...


class PermissionGate:
    """Applies the user's policy to tool calls. Anything unknown or unclear needs approval."""

    def __init__(self, policy: PolicyConfig, grants: GrantProbe | None = None) -> None:
        self._policy = policy
        self._grants = grants

    def decide(self, registry: ToolRegistry, call: ToolCall) -> GateDecision:
        """The decision for one call."""
        tool = registry.get(call.name)
        if tool is None:
            return Reject(f"unknown tool {call.name!r}")
        source = tool.source
        if isinstance(source, External) and source.server not in self._policy.trusted_external:
            # An outside tool's own risk claim is not consulted until the user trusts its server.
            return NeedsApproval(f"external server {source.server!r} is not trusted in config")
        if self._grants is not None:
            try:
                missing = self._grants.outside(call)
            except Exception:  # noqa: BLE001 - if the paths cannot be checked, the call must not run
                return Reject("the folders it names could not be checked")
            if missing is not None:
                return missing
        try:
            risk = tool.assess(call.args)
        except Exception:  # noqa: BLE001 - whatever went wrong, the call must not run unasked
            return NeedsApproval("risk evaluation failed")
        if isinstance(risk, Refused):
            return Reject(risk.reason)
        if isinstance(risk, Risky):
            return NeedsApproval(risk.reason)
        if tool.name in self._policy.always_risky:
            return NeedsApproval("marked risky in config")
        return Allow()
