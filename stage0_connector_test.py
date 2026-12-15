"""Stage 0: which MCP tools are available in non-interactive (scripted) mode?

CAVEAT (found in stage 1): this runs only one turn. claude.ai connectors connect
in the background and join the session from the second turn on, so this script
reports none even when they do load. See CLAUDE.md.

Read-only. Sends one trivial prompt, pre-approves no tools, stops after one turn,
and reports what the session loaded: built-in tools, MCP servers and their
status, and MCP tools. Also prints the run's cost estimate.

Run:  .venv/bin/python stage0_connector_test.py
"""

import asyncio
import os
import sys

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ResultMessage,
    SystemMessage,
    TextBlock,
    query,
)


async def main() -> None:
    options = ClaudeAgentOptions(
        allowed_tools=[],  # nothing pre-approved; scripted mode denies anything else
        max_turns=1,
        setting_sources=["user", "project"],  # pick up MCP servers configured the normal way
        cli_path=os.environ.get("CLAUDE_CLI") or None,
    )

    init_data = None
    async for msg in query(
        prompt="Reply with just the word: ok. Do not use any tools.",
        options=options,
    ):
        if isinstance(msg, SystemMessage) and msg.subtype == "init":
            init_data = msg.data
        elif isinstance(msg, AssistantMessage):
            text = "".join(b.text for b in msg.content if isinstance(b, TextBlock))
            if text:
                print(f"Reply: {text.strip()}")
        elif isinstance(msg, ResultMessage):
            print(f"Result: {msg.subtype}, turns={msg.num_turns}, "
                  f"duration={msg.duration_ms} ms")
            print(f"total_cost_usd (API-price estimate, not your plan's charge): "
                  f"{msg.total_cost_usd}")
            print(f"Token usage: {msg.usage}")

    if init_data is None:
        print("No init message received.", file=sys.stderr)
        sys.exit(1)

    tools = init_data.get("tools", [])
    mcp_tools = sorted(t for t in tools if t.startswith("mcp__"))
    builtin = sorted(t for t in tools if not t.startswith("mcp__"))

    print(f"\nCLI version: {init_data.get('claude_code_version', '?')}")
    print(f"Model: {init_data.get('model', '?')}")
    print(f"\nMCP servers ({len(init_data.get('mcp_servers', []))}):")
    for s in init_data.get("mcp_servers", []):
        print(f"  {s.get('status', '?'):<12} {s.get('name')}")

    print(f"\nMCP tools ({len(mcp_tools)}):")
    by_server: dict[str, list[str]] = {}
    for t in mcp_tools:
        _, server, name = t.split("__", 2)
        by_server.setdefault(server, []).append(name)
    for server, names in sorted(by_server.items()):
        print(f"  {server}: {', '.join(names)}")

    print(f"\nBuilt-in tools ({len(builtin)}): {', '.join(builtin)}")


if __name__ == "__main__":
    asyncio.run(main())
