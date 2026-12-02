"""LLM providers: Ollama (free, local — default), Anthropic (optional, paid), Fake (offline)."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from typing import Any

from stock_agent.llm.types import LLMResponse, Message, ToolCall, ToolSpec, Usage

THINK_SUFFIX = "+think"


class ProviderError(RuntimeError):
    """Non-retryable provider failure (bad request, auth, model missing)."""


class TransientProviderError(RuntimeError):
    """Retryable failure (rate limit, overload, network)."""


# ----------------------------------------------------------------------------- Ollama
class OllamaProvider:
    name = "ollama"

    def __init__(self, host: str, timeout: float = 600.0) -> None:
        import ollama  # noqa: PLC0415

        self._ollama = ollama
        self.client = ollama.Client(host=host, timeout=timeout)

    def _messages(self, system: str, messages: list[Message]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = [{"role": "system", "content": system}] if system else []
        for m in messages:
            if m.role == "tool":
                out.append({"role": "tool", "content": m.content, "tool_name": m.name or ""})
            elif m.role == "assistant":
                msg: dict[str, Any] = {"role": "assistant", "content": m.content}
                if m.tool_calls:
                    msg["tool_calls"] = [
                        {"function": {"name": c.name, "arguments": c.arguments}}
                        for c in m.tool_calls
                    ]
                out.append(msg)
            else:
                out.append({"role": "user", "content": m.content})
        return out

    def chat(
        self,
        *,
        model: str,
        system: str,
        messages: list[Message],
        tools: list[ToolSpec] | None,
        schema: dict[str, Any] | None,
        max_tokens: int,
        task: str,
    ) -> LLMResponse:
        think = model.endswith(THINK_SUFFIX)
        name = model.removesuffix(THINK_SUFFIX)
        try:
            r = self.client.chat(
                model=name,
                messages=self._messages(system, messages),
                tools=[
                    {
                        "type": "function",
                        "function": {
                            "name": t.name,
                            "description": t.description,
                            "parameters": t.parameters,
                        },
                    }
                    for t in tools or []
                ]
                or None,
                format=schema,
                think=think,
                options={"num_predict": max_tokens, "temperature": 0, "seed": 7, "num_ctx": 16384},
            )
        except self._ollama.ResponseError as exc:
            if getattr(exc, "status_code", 0) in (429, 500, 502, 503):
                raise TransientProviderError(str(exc)) from exc
            raise ProviderError(str(exc)) from exc
        except (ConnectionError, OSError) as exc:
            raise TransientProviderError(f"ollama unreachable: {exc}") from exc
        msg = r.message
        calls = [
            ToolCall(
                id=uuid.uuid4().hex[:12],
                name=c.function.name,
                arguments=dict(c.function.arguments or {}),
            )
            for c in (msg.tool_calls or [])
        ]
        return LLMResponse(
            text=msg.content or "",
            tool_calls=calls,
            usage=Usage(input_tokens=r.prompt_eval_count or 0, output_tokens=r.eval_count or 0),
            model=model,
            stop_reason="tool_use" if calls else (r.done_reason or "stop"),
        )


# ----------------------------------------------------------------------------- Anthropic
FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5", "claude-fable-5-2"}


class AnthropicProvider:
    """Claude via the official SDK. Structured outputs through ``output_config.format``;
    prompt caching on the stable system prompt; server-side refusal fallbacks on models that
    support them. No forced tool_choice (rejected on Opus/Sonnet 5.5) — tools use ``auto``."""

    name = "anthropic"

    def __init__(self, api_key: str | None = None) -> None:
        import anthropic  # noqa: PLC0415

        self._anthropic = anthropic
        self.client = anthropic.Anthropic(api_key=api_key) if api_key else anthropic.Anthropic()

    @staticmethod
    def _messages(messages: list[Message]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for m in messages:
            if m.role == "assistant":
                if m.raw is not None:  # replay provider content unchanged (thinking blocks)
                    out.append({"role": "assistant", "content": m.raw})
                    continue
                blocks: list[dict[str, Any]] = []
                if m.content:
                    blocks.append({"type": "text", "text": m.content})
                blocks += [
                    {"type": "tool_use", "id": c.id, "name": c.name, "input": c.arguments}
                    for c in m.tool_calls
                ]
                out.append({"role": "assistant", "content": blocks})
            elif m.role == "tool":
                block = {
                    "type": "tool_result",
                    "tool_use_id": m.tool_call_id,
                    "content": m.content,
                    "is_error": m.is_error,
                }
                if (
                    out
                    and out[-1]["role"] == "user"
                    and isinstance(out[-1]["content"], list)
                    and out[-1]["content"]
                    and out[-1]["content"][0].get("type") == "tool_result"
                ):
                    out[-1]["content"].append(block)  # all results of one turn in one message
                else:
                    out.append({"role": "user", "content": [block]})
            else:
                out.append({"role": "user", "content": m.content})
        return out

    def chat(
        self,
        *,
        model: str,
        system: str,
        messages: list[Message],
        tools: list[ToolSpec] | None,
        schema: dict[str, Any] | None,
        max_tokens: int,
        task: str,
    ) -> LLMResponse:
        a = self._anthropic
        kwargs: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            "messages": self._messages(messages),
        }
        if tools:
            kwargs["tools"] = [
                {"name": t.name, "description": t.description, "input_schema": t.parameters}
                for t in tools
            ]
        if schema is not None:
            kwargs["output_config"] = {"format": {"type": "json_schema", "schema": schema}}
        try:
            if model in FALLBACK_MODELS:
                resp = self.client.beta.messages.create(
                    betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs
                )
            else:
                resp = self.client.messages.create(**kwargs)
        except (a.RateLimitError, a.APIConnectionError, a.InternalServerError) as exc:
            raise TransientProviderError(str(exc)) from exc
        except a.APIStatusError as exc:
            if exc.status_code >= 500:
                raise TransientProviderError(str(exc)) from exc
            raise ProviderError(str(exc)) from exc
        if resp.stop_reason == "refusal":
            raise ProviderError(f"model refused ({getattr(resp, 'stop_details', None)})")
        text = "".join(b.text for b in resp.content if b.type == "text")
        calls = [
            ToolCall(id=b.id, name=b.name, arguments=dict(b.input))
            for b in resp.content
            if b.type == "tool_use"
        ]
        u = resp.usage
        return LLMResponse(
            text=text,
            tool_calls=calls,
            usage=Usage(
                input_tokens=u.input_tokens or 0,
                output_tokens=u.output_tokens or 0,
                cache_read_tokens=getattr(u, "cache_read_input_tokens", 0) or 0,
                cache_write_tokens=getattr(u, "cache_creation_input_tokens", 0) or 0,
            ),
            model=resp.model,
            stop_reason=str(resp.stop_reason),
            raw=[b.model_dump(exclude_none=True) for b in resp.content],
        )


# ----------------------------------------------------------------------------- Fake
FakePolicy = Callable[
    [str, list[Message], list[ToolSpec] | None, dict[str, Any] | None], LLMResponse
]


class FakeLLM:
    """Deterministic provider for CI, tests and the demo.

    Looks up a recorded response in ``fixtures`` keyed by (task, input hash); otherwise asks the
    task's registered policy — small deterministic functions that behave like a careful model
    (call the right tools, ground every claim). Unknown tasks raise.
    """

    name = "fake"

    def __init__(self, fixtures: dict[str, dict[str, Any]] | None = None) -> None:
        self.fixtures = fixtures or {}
        self.policies: dict[str, FakePolicy] = {}
        self.calls: list[tuple[str, str]] = []

    def register(self, task: str, policy: FakePolicy) -> None:
        self.policies[task] = policy

    @staticmethod
    def key(task: str, system: str, messages: list[Message]) -> str:
        import hashlib  # noqa: PLC0415

        blob = json.dumps([system, [(m.role, m.content, m.name) for m in messages]], sort_keys=True)
        return f"{task}:{hashlib.sha256(blob.encode()).hexdigest()[:16]}"

    def chat(
        self,
        *,
        model: str,
        system: str,
        messages: list[Message],
        tools: list[ToolSpec] | None,
        schema: dict[str, Any] | None,
        max_tokens: int,
        task: str,
    ) -> LLMResponse:
        k = self.key(task, system, messages)
        self.calls.append((task, k))
        if k in self.fixtures:
            f = self.fixtures[k]
            return LLMResponse(
                text=f.get("text", ""),
                tool_calls=[ToolCall(**c) for c in f.get("tool_calls", [])],
                usage=Usage(**f.get("usage", {})),
                model="fake",
                stop_reason=f.get("stop", "end_turn"),
            )
        policy = self.policies.get(task)
        if policy is None:
            raise ProviderError(f"FakeLLM has no fixture or policy for task {task!r}")
        resp = policy(system, messages, tools, schema)
        resp.usage.input_tokens = resp.usage.input_tokens or sum(
            len(m.content) // 4 for m in messages
        )
        resp.usage.output_tokens = resp.usage.output_tokens or len(resp.text) // 4
        return resp


def fake_text(text: str) -> LLMResponse:
    return LLMResponse(
        text=text, tool_calls=[], usage=Usage(), model="fake", stop_reason="end_turn"
    )


def fake_tool(name: str, **arguments: Any) -> LLMResponse:
    return LLMResponse(
        text="",
        tool_calls=[ToolCall(uuid.uuid4().hex[:8], name, arguments)],
        usage=Usage(),
        model="fake",
        stop_reason="tool_use",
    )
