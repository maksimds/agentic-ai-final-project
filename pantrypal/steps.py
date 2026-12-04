"""Prints which agent is running, every handoff, and every tool call to the
terminal, so a run shows how control moves between agents. Used by
`run_pantrypal.py --steps` and `demo_offline.py`.

This is a plain print-to-console hook (agents.RunHooks). It is not tracing or
observability: nothing is sent anywhere, and SDK tracing stays disabled in
config.py."""

from __future__ import annotations

from agents import RunHooks


def _short(text: object, limit: int = 160) -> str:
    text = str(text).replace("\n", " ")
    return text if len(text) <= limit else text[: limit - 3] + "..."


class StepPrinter(RunHooks):
    def __init__(self, printer=print):
        self.print = printer

    def note(self, text: str) -> None:
        """A step taken by orchestrator code rather than by an agent."""
        self.print(f"  [orchestrator] {text}")

    async def on_agent_start(self, context, agent) -> None:
        self.print(f"  [agent] {agent.name} is running")

    async def on_handoff(self, context, from_agent, to_agent) -> None:
        self.print(f"  [handoff] {from_agent.name} -> {to_agent.name}")

    async def on_tool_start(self, context, agent, tool) -> None:
        self.print(f"  [tool] {agent.name} calls {tool.name}")

    async def on_tool_end(self, context, agent, tool, result) -> None:
        self.print(f"  [tool result] {tool.name}: {_short(result)}")
