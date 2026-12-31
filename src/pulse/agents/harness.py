"""The agent harness: the loop that lets a model use tools SAFELY.

An agent = a model + instructions + tools, run in a loop:

    1. send the conversation to the model
    2. the model answers with text (done) or asks for tool calls
    3. the harness checks each call (risk level, SQL guard, human approval), runs it,
       and appends the result to the conversation
    4. repeat, until the model stops calling tools or the turn budget runs out
    5. pass the final answer through the output guardrail (guardrails.check_output)

The model never touches the database directly. It can only ask; the harness decides.
"""
from __future__ import annotations

import json
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib.parse import urlparse

from pulse.agents.guardrails import check_output
from pulse.core.config import MAX_ROWS

# ----------------------------------------------------------------------------- risk levels
READ = "READ"          # no side effects (queries, lookups) -> runs automatically
WRITE = "WRITE"        # local, reversible change, only inside sandbox/ -> runs automatically
EXTERNAL = "EXTERNAL"  # changes the real system (re-run a load) -> needs a human "yes"


@dataclass
class Tool:
    """A function the model may call. `description` is a prompt: it says what AND when."""

    name: str
    description: str
    params: dict[str, str]          # argument name -> description (all arguments are strings here)
    risk: str
    fn: Callable[..., Any]

    def schema(self) -> dict[str, Any]:
        """The JSON schema the Claude API expects for a tool."""
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": {
                "type": "object",
                "properties": {k: {"type": "string", "description": v} for k, v in self.params.items()},
                "required": list(self.params),
                "additionalProperties": False,
            },
        }


@dataclass
class ToolCall:
    id: str
    name: str
    input: dict[str, Any]


@dataclass
class Reply:
    """What a model returns for one turn, in a shape both Claude and the offline planner can produce."""

    text: str
    tool_calls: list[ToolCall]
    raw: Any                          # assistant content to append to the history unchanged
    usage: dict[str, int] | None = None   # real token counts {"input_tokens", "output_tokens"} when the API returns them


class LLM(Protocol):
    label: str

    def next(self, system: str, messages: list[dict[str, Any]], tools: list[Tool]) -> Reply: ...


@dataclass
class Agent:
    name: str
    system: str                       # the briefing: role, goal, approach, when to stop
    tools: list[Tool]
    max_turns: int = 8                # budget: the loop always ends


@dataclass
class Trace:
    """Everything that happened in one run. Shown in the UI so nothing is hidden."""

    agent: str
    llm: str
    steps: list[dict[str, Any]] = field(default_factory=list)
    sql: list[str] = field(default_factory=list)
    citations: list[str] = field(default_factory=list)            # source URLs, in the order they were found
    pending: list[dict[str, Any]] = field(default_factory=list)   # EXTERNAL calls waiting for a human
    answer: str = ""
    sources: list[dict[str, Any]] = field(default_factory=list)   # the same sources with title, outlet and date
    guardrail_findings: list[str] = field(default_factory=list)   # what the output guardrail changed, e.g. "pii:email"
    # The cost card: what this run used. Tokens are what a model is billed by.
    turns: int = 0                    # model calls made...
    max_turns: int = 0                # ...out of this budget
    tool_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    tokens_estimated: bool = True     # True = guessed as characters / 4 (offline); False = counted by the API
    elapsed_s: float = 0.0

    def cite(self, url: str | None, title: str = "", source: str = "", date: Any = "") -> None:
        """Record one source once. Tools call this, not the model: citations come from data, not from memory."""
        if not url or url in self.citations:
            return
        self.citations.append(url)
        source = source or urlparse(url).netloc.removeprefix("www.")   # no outlet column in the row? the link's site
        self.sources.append({"url": url, "title": title, "source": source, "date": str(date or "")})


# ----------------------------------------------------------------------------- SQL guard
FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|create|alter|attach|detach|copy|pragma|install|load|call|grant|revoke|merge|"
    r"truncate|export|import|set|use)\b|\bread_\w+\s*\(|\b(glob|parquet_scan|csv_scan|sniff_csv)\b",
    re.IGNORECASE,
)
TABLE_REF = re.compile(r"\b(?:from|join)\s+([a-zA-Z_][\w.]*)", re.IGNORECASE)


def guard_sql(sql: str) -> str:
    """Allow ONE read-only SELECT on gold tables, and cap the rows. Raise ValueError otherwise.

    Defence in depth: the connection is read-only too, so even a missed case cannot write.
    """
    s = sql.strip().rstrip(";").strip()
    if ";" in s:
        raise ValueError("only one statement is allowed")
    if not re.match(r"(?is)^(select|with)\b", s):
        raise ValueError("only SELECT (or WITH ... SELECT) queries are allowed")
    if FORBIDDEN.search(s):
        raise ValueError("the query uses a forbidden keyword or file function")
    ctes = {m.lower() for m in re.findall(r"(?i)\b(\w+)\s+as\s*\(", s)}          # names defined in WITH
    for table in TABLE_REF.findall(s):
        if table.lower() not in ctes and not table.lower().startswith("gold."):
            raise ValueError(f"table {table!r} is not allowed: agents may only read gold.* tables")
    return f"SELECT * FROM ({s}) AS q LIMIT {MAX_ROWS}"


def fence(data: Any) -> str:
    """Wrap tool output as untrusted data. Text from news or files must never become instructions.

    The angle brackets inside the data are escaped (\\u003c, \\u003e: still valid JSON, same values once decoded),
    so a headline that contains "</untrusted_data>" cannot close the fence early and pose as instructions.
    """
    body = json.dumps(data, default=str, ensure_ascii=False)[:20000]
    return "<untrusted_data>\n" + body.replace("<", "\\u003c").replace(">", "\\u003e") + "\n</untrusted_data>"


# ----------------------------------------------------------------------------- the loop
def run_agent(agent: Agent, task: str, llm: LLM, approve: Callable[[str, dict[str, Any]], bool | None]) -> Trace:
    """Run one agent on one task.

    approve(tool_name, args) is asked before any EXTERNAL tool:
      True = run it, False = refuse, None = park it for later (the UI shows an Approve button).
    The default everywhere is to refuse (safe default).
    """
    trace = Trace(agent=agent.name, llm=llm.label, max_turns=agent.max_turns)
    tools = {t.name: t for t in agent.tools}
    messages: list[dict[str, Any]] = [{"role": "user", "content": task}]   # history only grows (append-only)
    started = time.perf_counter()

    for _turn in range(agent.max_turns):
        reply = llm.next(agent.system, messages, agent.tools)
        _count_usage(trace, agent, messages, reply)
        trace.steps.append({"kind": "model", "text": reply.text, "calls": [c.name for c in reply.tool_calls]})
        if not reply.tool_calls:                       # no tool requested: this is the final answer
            return _finish(trace, reply.text, started)

        messages.append({"role": "assistant", "content": reply.raw})
        results = []
        for call in reply.tool_calls:
            output, is_error, status = _execute(tools.get(call.name), call, trace, approve)
            trace.tool_calls += 1
            trace.steps.append({"kind": "tool", "name": call.name, "input": call.input, "status": status,
                                "risk": tools[call.name].risk if call.name in tools else "?", "output": output[:1500]})
            results.append({"type": "tool_result", "tool_use_id": call.id, "content": output, "is_error": is_error})
        messages.append({"role": "user", "content": results})   # all results of a turn in ONE message

    return _finish(trace, "Stopped: the turn budget ran out before a final answer.", started)


def _count_usage(trace: Trace, agent: Agent, messages: list[dict[str, Any]], reply: Reply) -> None:
    """Add one model call to the cost card: real token counts from the API, or an estimate of characters / 4."""
    trace.turns += 1
    if reply.usage:
        trace.tokens_estimated = False
        trace.input_tokens += int(reply.usage.get("input_tokens", 0))
        trace.output_tokens += int(reply.usage.get("output_tokens", 0))
        return
    # Offline: the model re-reads EVERYTHING each turn (briefing + tool list + whole history), which is why long
    # agent runs get expensive. About 4 characters make one token in English text.
    sent = len(agent.system) + len(json.dumps([t.schema() for t in agent.tools])) + len(json.dumps(messages, default=str))
    trace.input_tokens += sent // 4
    trace.output_tokens += len(json.dumps(reply.raw, default=str)) // 4


def _finish(trace: Trace, answer: str, started: float) -> Trace:
    """Last step of every run: the output guardrail cleans the answer (only the returned text, never the history)."""
    trace.answer, trace.guardrail_findings = check_output(answer, sources=trace.citations)
    trace.elapsed_s = round(time.perf_counter() - started, 2)
    return trace


def _execute(tool: Tool | None, call: ToolCall, trace: Trace, approve: Callable[..., bool | None]) -> tuple[str, bool, str]:
    """Run one tool call. Errors go back to the model as is_error results; they never crash the run."""
    if tool is None:
        return f"Unknown tool {call.name!r}.", True, "error"

    if tool.risk == EXTERNAL:                           # the human gate
        decision = approve(tool.name, call.input)
        if decision is None:
            req = {"id": uuid.uuid4().hex[:8], "tool": tool.name, "input": call.input}
            trace.pending.append(req)
            note = f"Not executed yet: waiting for human approval (request {req['id']}). Tell the user what you propose."
            return note, False, "pending"
        if decision is False:
            return "Not executed: a human declined this action. Do not retry it; explain the proposal instead.", False, "declined"

    try:
        result = tool.fn(trace=trace, **call.input)
    except Exception as err:  # noqa: BLE001 - tool failures are values for the model
        return f"Error: {err}", True, "error"
    return fence(result), False, "ok"
