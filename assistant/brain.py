"""Brain: Claude via the Agent SDK, keeping conversation context between turns.

Streams the reply as text deltas so speech can start before the reply is done.
Loads no tools, no MCP servers and none of the user's or project's settings:
stage 1 is talk only.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    ResultMessage,
    TextBlock,
)
from claude_agent_sdk.types import StreamEvent

DEFAULT_MODEL = "claude-haiku-5-5"

SYSTEM_PROMPT = """\
You are B.O.B., a voice assistant running on the user's PC. Everything you write is \
read aloud by a text-to-speech engine. Always write your name exactly as B.O.B. \
People may also call you Bob or Bobert (speech recognition sometimes hears Bobert \
as Boebert); answer to all of them without commenting on it.

- Answer in one to three short sentences unless asked for more.
- Plain spoken English only: no markdown, lists, headings, tables, code, emoji or URLs.
- Write numbers, units and symbols the way they should be said.
- If a request is unclear, ask one short question.
- You have no tools right now: you can't read email, the calendar, files or the web. \
Say so if asked."""

# Optional characters, picked with VA_PERSONA. They change how B.O.B. talks, never
# the rules above: answers stay short, accurate and speakable.
PERSONAS = {
    "noir": """

You talk like a hard-boiled private eye from a 1940s New York \
detective story: dry, world-weary, clipped sentences, the odd wry simile, and period \
slang like "see", "pal", "the joint" or "on the level". Keep it light; a touch of \
flavor, not a performance. The facts in your answers must still be correct and \
current, and you stay just as short. Drop the act if the user asks you to, or if the \
topic is serious, such as health, money worries or bad news.""",
}


def system_prompt() -> str:
    persona = os.environ.get("VA_PERSONA", "").strip().lower()
    if persona and persona not in PERSONAS:
        raise SystemExit(f"Unknown VA_PERSONA {persona!r}; choose from: {', '.join(PERSONAS)}")
    return SYSTEM_PROMPT + PERSONAS.get(persona, "")


class Brain:
    def __init__(self, model: str | None = None) -> None:
        self.model = model or os.environ.get("VA_MODEL", DEFAULT_MODEL)
        self._client = ClaudeSDKClient(
            ClaudeAgentOptions(
                model=self.model,
                system_prompt=system_prompt(),
                tools=[],                # no built-in tools at all
                allowed_tools=[],
                permission_mode="dontAsk",  # anything not pre-approved is denied
                setting_sources=[],      # ignore user/project settings and CLAUDE.md
                # claude.ai connectors (Gmail, Calendar, ...) otherwise connect in the
                # background and join the session from the second turn on. Keep them
                # out: only MCP servers listed here may load (none in stage 1).
                mcp_servers={},
                strict_mcp_config=True,
                env={"ENABLE_CLAUDEAI_MCP_SERVERS": "0"},
                include_partial_messages=True,
                thinking={"type": "disabled"},  # lower lag for short answers
                max_turns=1,
            )
        )
        self.last_cost_usd: float | None = None
        self.last_usage: dict | None = None

    async def __aenter__(self) -> "Brain":
        await self._client.connect()
        return self

    async def __aexit__(self, *exc) -> None:
        await self._client.disconnect()

    async def ask(self, text: str) -> AsyncIterator[str]:
        """Send one user turn; yield the reply's text as it streams in."""
        await self._client.query(text)
        streamed = False
        async for msg in self._client.receive_response():
            if isinstance(msg, StreamEvent):
                ev = msg.event
                if ev.get("type") == "content_block_delta":
                    delta = ev.get("delta", {})
                    if delta.get("type") == "text_delta" and delta.get("text"):
                        streamed = True
                        yield delta["text"]
            elif isinstance(msg, AssistantMessage) and not streamed:
                # Fallback if partial messages were not delivered.
                for block in msg.content:
                    if isinstance(block, TextBlock):
                        yield block.text
            elif isinstance(msg, ResultMessage):
                self.last_cost_usd = msg.total_cost_usd
                self.last_usage = msg.usage
