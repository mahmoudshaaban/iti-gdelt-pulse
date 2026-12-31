"""Live mode: Claude plans every step through the Anthropic API.

Credentials: `ant auth login` (or set ANTHROPIC_API_KEY). Costs money: only used with --live.
On Databricks, the notebook puts the key from a secret scope into ANTHROPIC_API_KEY first.
"""
from __future__ import annotations

from typing import Any

from pulse.agents.harness import Reply, Tool, ToolCall
from pulse.core.config import CLAUDE_MODEL


class ClaudeLLM:
    def __init__(self, model: str = CLAUDE_MODEL, effort: str = "medium") -> None:
        import anthropic  # imported here so offline mode works without the package configured

        self.client = anthropic.Anthropic()          # reads ANTHROPIC_API_KEY or the `ant auth login` profile
        self.model = model
        self.effort = effort                        # low | medium | high: how hard the model thinks
        self.label = f"live: {model}"

    def next(self, system: str, messages: list[dict[str, Any]], tools: list[Tool]) -> Reply:
        # Our messages and tools are plain dicts (the same shape the offline planner uses), not the SDK's
        # TypedDicts, so mypy cannot match an overload. The API accepts them as they are.
        resp = self.client.beta.messages.create(  # type: ignore[call-overload]
            model=self.model,
            max_tokens=16000,
            system=system,
            messages=messages,
            tools=[t.schema() for t in tools],
            output_config={"effort": self.effort},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",                    # if the model declines, the API retries on a fallback model
        )
        text = "".join(b.text for b in resp.content if b.type == "text")
        # Run tools ONLY when the model stopped to call them; any other stop (refusal, max_tokens) ends the run.
        calls = [ToolCall(b.id, b.name, dict(b.input)) for b in resp.content if b.type == "tool_use"]
        if resp.stop_reason != "tool_use":
            calls = []
        if resp.stop_reason not in ("tool_use", "end_turn"):
            text = (text + f"\n\n[stopped: {resp.stop_reason}]").strip()
        usage = {"input_tokens": resp.usage.input_tokens, "output_tokens": resp.usage.output_tokens}  # for the cost card
        return Reply(text=text, tool_calls=calls, raw=resp.content, usage=usage)   # raw content goes back unchanged
