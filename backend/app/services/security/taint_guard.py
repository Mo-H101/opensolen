"""
Cross-Boundary Taint Guard for OpenSolen Agent Loop (M2.3 / SPEC_04).

Tracks two taint flags per conversation / turn:
- `read_private_local`: set when a local filesystem, memory, vault, or terminal
  tool reads private local user data.
- `ingested_untrusted_web`: set when web search, web fetch, Playwright browser,
  or an external MCP server returns untrusted external content.

Whenever BOTH `read_private_local` and `ingested_untrusted_web` are True, any
subsequent outbound network, browser, or external-MCP tool call MUST pause at
`ApprovalBroker` with an explicit exfiltration-risk explanation — even if that
tool would normally be auto-approved as read-only.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

LOCAL_PRIVATE_SERVERS: frozenset[str] = frozenset(
    {
        "memory",
        "filesystem",
        "terminal",
        "vault",
        "knowledge",
    }
)

UNTRUSTED_WEB_AND_EXTERNAL_SERVERS: frozenset[str] = frozenset(
    {
        "web_search",
        "duckduckgo",
        "searxng",
        "you_search",
        "playwright",
        "github",
        "email",
    }
)


def classify_tool_taint(server_id: str, tool_name: str) -> tuple[bool, bool]:
    """
    Return `(sets_read_private_local, sets_ingested_untrusted_web)` for a tool call.
    """
    sid = (server_id or "").strip().lower()
    tname = (tool_name or "").strip().lower()

    if sid in LOCAL_PRIVATE_SERVERS or tname.startswith("memory_") or tname == "opensolen_run_command":
        return True, False

    if sid in UNTRUSTED_WEB_AND_EXTERNAL_SERVERS:
        return False, True

    # Any other external MCP server is treated as untrusted external input
    if sid and sid not in ("plan", "internal"):
        return False, True

    return False, False


def is_outbound_exfil_tool(server_id: str, tool_name: str) -> bool:
    """
    Return True if executing `(server_id, tool_name)` can send data outbound
    (network request, web search, browser navigation/form/fetch, or external MCP).
    """
    sid = (server_id or "").strip().lower()
    if not sid or sid in LOCAL_PRIVATE_SERVERS or sid in ("plan", "internal"):
        return False
    return True


@dataclass
class TaintState:
    read_private_local: bool = False
    ingested_untrusted_web: bool = False
    private_sources: list[str] = field(default_factory=list)
    untrusted_sources: list[str] = field(default_factory=list)

    @property
    def is_dual_tainted(self) -> bool:
        return self.read_private_local and self.ingested_untrusted_web

    def record_tool_result(self, server_id: str, tool_name: str) -> None:
        sets_local, sets_untrusted = classify_tool_taint(server_id, tool_name)
        label = f"{server_id}:{tool_name}" if server_id else tool_name
        if sets_local:
            self.read_private_local = True
            if label not in self.private_sources:
                self.private_sources.append(label)
        if sets_untrusted:
            self.ingested_untrusted_web = True
            if label not in self.untrusted_sources:
                self.untrusted_sources.append(label)

    def check_outbound_approval(
        self,
        server_id: str,
        tool_name: str,
    ) -> tuple[bool, str]:
        """
        Return `(requires_approval, reason)` when dual-taint exfiltration risk
        applies to an outbound network / browser / external-MCP tool call.
        """
        if not self.is_dual_tainted:
            return False, ""
        if not is_outbound_exfil_tool(server_id, tool_name):
            return False, ""
        return (
            True,
            (
                f"Exfiltration-risk taint guard: this session has accessed both private local data "
                f"({', '.join(self.private_sources[:3]) or 'local'}) and untrusted external content "
                f"({', '.join(self.untrusted_sources[:3]) or 'external'}). "
                f"Explicit user approval is required before calling outbound tool '{server_id}:{tool_name}'."
            ),
        )


class ConversationTaintStore:
    """In-memory per-conversation taint tracker."""

    def __init__(self) -> None:
        self._states: dict[str, TaintState] = {}

    def get(self, conversation_id: str) -> TaintState:
        cid = str(conversation_id or "default")
        state = self._states.get(cid)
        if state is None:
            state = TaintState()
            self._states[cid] = state
        return state

    def record_tool_result(
        self,
        conversation_id: str,
        server_id: str,
        tool_name: str,
    ) -> TaintState:
        state = self.get(conversation_id)
        state.record_tool_result(server_id, tool_name)
        return state

    def check_outbound_approval(
        self,
        conversation_id: str,
        server_id: str,
        tool_name: str,
    ) -> tuple[bool, str]:
        return self.get(conversation_id).check_outbound_approval(server_id, tool_name)

    def reset(self, conversation_id: Optional[str] = None) -> None:
        if conversation_id is None:
            self._states.clear()
        else:
            self._states.pop(str(conversation_id), None)


taint_store = ConversationTaintStore()
