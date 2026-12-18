"""EdithAgent — routes channel messages (Telegram) through the EDITH brain.

The brain adds Gmail (read + approval-gated send) and live data tools on top
of the OmniRoute cloud combo; see ``edith.server.edith_brain``.
"""

from __future__ import annotations

from typing import Any, Optional

from edith.agents._stubs import AgentContext, AgentResult, BaseAgent
from edith.core.registry import AgentRegistry


@AgentRegistry.register("edith")
class EdithAgent(BaseAgent):
    agent_id = "edith"

    def run(
        self, input: str, context: Optional[AgentContext] = None, **kwargs: Any
    ) -> AgentResult:
        from edith.engine._openai_compat import messages_to_dicts
        from edith.server.edith_brain import reply

        self._emit_turn_start(input)
        messages = messages_to_dicts(self._build_messages(input, context))
        # ponytail: one draft slot for the channel; Telegram is locked to one chat.
        text, _ = reply("telegram", messages)
        from edith.engine.openai_compat_engines import OmniRouteEngine

        text = OmniRouteEngine._persona(text)  # name swapped in by the channel
        self._emit_turn_end(content_length=len(text))
        return AgentResult(content=text, turns=1)


__all__ = ["EdithAgent"]
