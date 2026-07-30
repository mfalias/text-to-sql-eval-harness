"""The agent loop — a deliberately simple tool loop over one task.

One task in, one ``TaskTrace`` out (scoring attached later by the runner). The
loop is provider-agnostic: it talks only to a ``Provider``, which in this
milestone is the caching wrapper around the mock, and later the caching wrapper
around the real client — the loop does not change.

Turn cap: at most ``turn_cap`` model calls. If the agent never submits within
that budget the run stops with ``stop_condition="turn_cap"`` and no SQL — a
real, classifiable failure mode, not an error.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..providers.base import LLMRequest, Provider
from ..providers.cache import request_key
from ..report.trace import Step, TaskTrace
from . import prompts
from .tools import SUBMIT_TOOL, TOOL_DEFS, ToolExecutor

AGENT_VERSION = "0.1.0"
DEFAULT_TURN_CAP = 6


def build_first_round_request(
    *,
    corpus_root: str | Path,
    db_id: str,
    question: str,
    evidence: str,
    model: str,
    thinking: str = "disabled",
    max_tokens: int = 2048,
) -> LLMRequest:
    """The exact round-1 request a task would send, built without sending it.

    Exists so the pre-run cost estimate counts tokens on the **real** prompt —
    same system text, same tool schemas, same user message — rather than on a
    reconstruction that could drift from the loop it is meant to model. If this
    and ``run_task`` ever disagree, the estimate is measuring the wrong thing,
    which is why the request is built here and not in the runner.
    """
    return LLMRequest(
        model=model,
        system=prompts.SYSTEM_PROMPT,
        tools=TOOL_DEFS,
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": prompts.build_user_message(question, evidence, db_id),
                    }
                ],
            }
        ],
        max_tokens=max_tokens,
        thinking=thinking,
    )


def run_task(
    provider: Provider,
    *,
    corpus_root: str | Path,
    suite_id: str,
    row_index: int,
    question_id: int,
    db_id: str,
    difficulty: str,
    question: str,
    evidence: str,
    model: str,
    thinking: str = "disabled",
    max_tokens: int = 2048,
    turn_cap: int = DEFAULT_TURN_CAP,
    harness_sha: str = "unknown",
) -> TaskTrace:
    executor = ToolExecutor(corpus_root, db_id)
    system = prompts.SYSTEM_PROMPT
    user_text = prompts.build_user_message(question, evidence, db_id)
    messages: list[dict[str, Any]] = [
        {"role": "user", "content": [{"type": "text", "text": user_text}]}
    ]

    steps: list[Step] = []
    tool_call_sequence: list[str] = []
    tables_requested: list[str] = []
    final_sql: str | None = None
    stop_condition = "turn_cap"

    for _ in range(turn_cap):
        req = LLMRequest(
            model=model,
            system=system,
            tools=TOOL_DEFS,
            messages=messages,
            max_tokens=max_tokens,
            thinking=thinking,
        )
        key = request_key(req)
        resp = provider.complete(req)
        steps.append(Step.from_response(key, resp))
        messages.append({"role": "assistant", "content": resp.content})

        tool_uses = resp.tool_uses
        for tu in tool_uses:
            tool_call_sequence.append(tu.get("name", "?"))

        submit = next(
            (tu for tu in tool_uses if tu.get("name") == SUBMIT_TOOL), None
        )
        if submit is not None:
            final_sql = (submit.get("input") or {}).get("sql")
            stop_condition = "submitted"
            break

        if not tool_uses:
            # The model ended its turn without a tool call and without
            # submitting — no SQL produced.
            stop_condition = "ended_no_sql"
            break

        tool_results = []
        for tu in tool_uses:
            name = tu.get("name", "?")
            tin = tu.get("input") or {}
            if name == "describe_tables":
                tables_requested.extend(tin.get("tables", []))
            res = executor.execute(name, tin)
            tool_results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": tu.get("id"),
                    "content": res.content,
                    "is_error": res.is_error,
                }
            )
        messages.append({"role": "user", "content": tool_results})

    return TaskTrace(
        suite_id=suite_id,
        row_index=row_index,
        question_id=question_id,
        db_id=db_id,
        difficulty=difficulty,
        question=question,
        evidence=evidence,
        provider=getattr(provider, "name", "unknown"),
        model=model,
        thinking=thinking,
        prompt_version=prompts.PROMPT_VERSION,
        agent_version=AGENT_VERSION,
        harness_sha=harness_sha,
        turn_cap=turn_cap,
        transcript=messages,
        system=system,
        steps=steps,
        final_sql=final_sql,
        tool_call_sequence=tool_call_sequence,
        tables_requested=_dedupe(tables_requested),
        stop_condition=stop_condition,
        n_rounds=len(steps),
    )


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for x in items:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out
