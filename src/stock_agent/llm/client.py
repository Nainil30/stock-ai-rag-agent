"""LLM facade (SPEC §11.1): model routing, structured outputs with one repair retry, tool loops
with step/token/USD budgets, retries with backoff, cost accounting, tracing, ``llm_calls`` rows.
"""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from stock_agent.config import Settings, config_path, load_yaml
from stock_agent.llm.providers import (
    AnthropicProvider,
    FakeLLM,
    OllamaProvider,
    ProviderError,
    TransientProviderError,
)
from stock_agent.llm.types import LLMResponse, Message, Provider, ToolSpec, Usage, strict_schema
from stock_agent.logging import get_logger
from stock_agent.tracing import current_trace_id, span

log = get_logger(__name__)
T = TypeVar("T", bound=BaseModel)
JSON_BLOCK = re.compile(r"\{.*\}", re.S)


class BudgetExceededError(RuntimeError):
    pass


class StructuredOutputError(RuntimeError):
    pass


@dataclass
class TaskConfig:
    tier: str = "balanced"
    max_tokens: int = 4000
    max_steps: int = 10


@dataclass
class CallRecord:
    trace_id: str | None
    run_id: str | None
    task: str
    model: str
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    usd: float
    latency_ms: float
    ok: bool
    ts: datetime


@dataclass
class ToolTrace:
    name: str
    arguments: dict[str, Any]
    ok: bool
    latency_ms: float
    result_preview: str


@dataclass
class AgentResult:
    text: str
    messages: list[Message]
    steps: int
    tool_trace: list[ToolTrace] = field(default_factory=list)
    stopped: str = "done"  # done | max_steps | budget | error
    error: str | None = None


ToolFn = Callable[..., Any]


def _expand(value: str) -> str:
    return re.sub(r"\$\{(\w+)\}", lambda m: os.environ.get(m.group(1), m.group(0)), value)


class LLM:
    def __init__(
        self,
        provider: Provider,
        models_cfg: dict[str, Any],
        settings: Settings,
        *,
        run_id: str | None = None,
        recorder: Callable[[CallRecord], None] | None = None,
        max_usd: float | None = None,
    ) -> None:
        self.provider = provider
        self.cfg = models_cfg
        self.settings = settings
        self.run_id = run_id
        self.recorder = recorder
        self.max_usd = settings.llm_max_usd_per_run if max_usd is None else max_usd
        self.spent_usd = 0.0
        self.records: list[CallRecord] = []
        self.overrides: dict[str, str] = {}  # task → model (model comparison)

    # ------------------------------------------------------------------ routing / cost
    def task_config(self, task: str) -> TaskConfig:
        raw = self.cfg.get("tasks", {}).get(task, {})
        return TaskConfig(**{k: v for k, v in raw.items() if k in TaskConfig.__dataclass_fields__})

    def model_for(self, task: str) -> str:
        if task in self.overrides:
            return self.overrides[task]
        tier = self.task_config(task).tier
        tiers = self.cfg.get("tiers", {}).get(self.provider.name, {})
        model = str(tiers.get(tier, "fake"))
        model = _expand(model)
        if model.startswith("${"):
            model = {
                "fast": self.settings.model_fast,
                "balanced": self.settings.model_balanced,
                "deep": self.settings.model_deep,
            }[tier]
        return model

    def cost(self, model: str, u: Usage) -> float:
        p = self.cfg.get("pricing_per_mtok", {}).get(model)
        if not p:
            return 0.0
        return (
            u.input_tokens * (p.get("input") or 0)
            + u.output_tokens * (p.get("output") or 0)
            + u.cache_read_tokens * (p.get("cache_read") or 0)
            + u.cache_write_tokens * (p.get("cache_write") or 0)
        ) / 1e6

    # ------------------------------------------------------------------ raw call
    @retry(
        retry=retry_if_exception_type(TransientProviderError),
        wait=wait_exponential(multiplier=1, min=1, max=20),
        stop=stop_after_attempt(4),
        reraise=True,
    )
    def _call(self, **kwargs: Any) -> LLMResponse:
        return self.provider.chat(**kwargs)

    def chat(
        self,
        task: str,
        system: str,
        messages: list[Message],
        *,
        tools: list[ToolSpec] | None = None,
        schema: dict[str, Any] | None = None,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        if self.spent_usd >= self.max_usd > 0:
            raise BudgetExceededError(f"LLM budget ${self.max_usd:.2f} spent")
        model = self.model_for(task)
        mt = max_tokens or self.task_config(task).max_tokens
        t0 = time.perf_counter()
        ok = False
        usage = Usage()
        with span(
            "llm." + task,
            **{
                "gen_ai.system": self.provider.name,
                "gen_ai.request.model": model,
                "run_id": self.run_id,
            },
        ) as sp:
            try:
                resp = self._call(
                    model=model,
                    system=system,
                    messages=messages,
                    tools=tools,
                    schema=schema,
                    max_tokens=mt,
                    task=task,
                )
                usage = resp.usage
                ok = True
                return resp
            finally:
                latency = (time.perf_counter() - t0) * 1000
                usd = self.cost(model, usage)
                self.spent_usd += usd
                sp.set_attribute("gen_ai.usage.input_tokens", usage.input_tokens)
                sp.set_attribute("gen_ai.usage.output_tokens", usage.output_tokens)
                sp.set_attribute("gen_ai.usage.cache_read_tokens", usage.cache_read_tokens)
                sp.set_attribute("gen_ai.usage.cost", usd)
                sp.set_attribute("latency_ms", latency)
                rec = CallRecord(
                    trace_id=current_trace_id(),
                    run_id=self.run_id,
                    task=task,
                    model=model,
                    input_tokens=usage.input_tokens,
                    output_tokens=usage.output_tokens,
                    cache_read_tokens=usage.cache_read_tokens,
                    cache_write_tokens=usage.cache_write_tokens,
                    usd=usd,
                    latency_ms=latency,
                    ok=ok,
                    ts=datetime.now(UTC).replace(tzinfo=None),
                )
                self.records.append(rec)
                if self.recorder is not None:
                    try:
                        self.recorder(rec)
                    except Exception as exc:
                        log.warning("llm call record failed", error=str(exc))

    # ------------------------------------------------------------------ structured
    def complete_structured(self, task: str, system: str, user: str, schema: type[T]) -> T:
        """Structured output validated against ``schema``; one repair retry, then error."""
        js = strict_schema(schema)
        messages = [Message("user", user)]
        resp = self.chat(task, system, messages, schema=js)
        try:
            return _parse(resp.text, schema)
        except (ValidationError, ValueError) as first:
            messages += [
                Message("assistant", resp.text, raw=resp.raw),
                Message(
                    "user",
                    "Your previous reply did not validate against the required JSON "
                    f"schema: {str(first)[:800]}\nReply again with only valid JSON.",
                ),
            ]
            resp = self.chat(task, system, messages, schema=js)
            try:
                return _parse(resp.text, schema)
            except (ValidationError, ValueError) as second:
                raise StructuredOutputError(
                    f"{task}: invalid structured output: {second}"
                ) from second

    # ------------------------------------------------------------------ tool loop
    def run_tools(
        self,
        task: str,
        system: str,
        user: str,
        tools: dict[str, tuple[ToolSpec, ToolFn]],
        *,
        max_steps: int | None = None,
        on_tool: Callable[[ToolTrace], None] | None = None,
    ) -> AgentResult:
        steps_cap = max_steps or self.task_config(task).max_steps
        specs = [spec for spec, _ in tools.values()]
        messages: list[Message] = [Message("user", user)]
        trace: list[ToolTrace] = []
        for step in range(1, steps_cap + 1):
            try:
                resp = self.chat(task, system, messages, tools=specs)
            except BudgetExceededError as exc:
                return AgentResult("", messages, step - 1, trace, "budget", str(exc))
            except (ProviderError, TransientProviderError) as exc:
                return AgentResult("", messages, step - 1, trace, "error", str(exc))
            messages.append(
                Message("assistant", resp.text, tool_calls=resp.tool_calls, raw=resp.raw)
            )
            if not resp.tool_calls:
                return AgentResult(resp.text, messages, step, trace, "done")
            for call in resp.tool_calls:
                t0 = time.perf_counter()
                entry = tools.get(call.name)
                with span(f"tool.{call.name}", task=task, run_id=self.run_id):
                    if entry is None:
                        out, ok = f"unknown tool {call.name!r}; allowed: {sorted(tools)}", False
                    else:
                        try:
                            out, ok = _to_text(entry[1](**call.arguments)), True
                        except Exception as exc:
                            out, ok = f"tool error: {type(exc).__name__}: {exc}", False
                tt = ToolTrace(
                    call.name, call.arguments, ok, (time.perf_counter() - t0) * 1000, out[:300]
                )
                trace.append(tt)
                if on_tool is not None:
                    on_tool(tt)
                messages.append(
                    Message("tool", out, tool_call_id=call.id, name=call.name, is_error=not ok)
                )
        return AgentResult("", messages, steps_cap, trace, "max_steps")


def _to_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, BaseModel):
        return value.model_dump_json()
    return json.dumps(value, default=str)


def _parse(text: str, schema: type[T]) -> T:
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`").split("\n", 1)[-1]
    try:
        return schema.model_validate_json(text)
    except ValidationError:
        m = JSON_BLOCK.search(text)
        if m is None:
            raise
        return schema.model_validate_json(m.group(0))


# ---------------------------------------------------------------------- factory
def load_models_cfg(config_dir: Path) -> dict[str, Any]:
    cfg: dict[str, Any] = load_yaml(config_path(config_dir, "models.yaml"))
    return cfg


def make_provider(settings: Settings, fake: FakeLLM | None = None) -> Provider:
    kind = settings.effective_llm_provider
    if kind == "fake":
        from stock_agent.llm.fake_policies import default_fake  # noqa: PLC0415

        return fake or default_fake()
    if kind == "anthropic":
        key = settings.anthropic_api_key.get_secret_value() if settings.anthropic_api_key else None
        return AnthropicProvider(key)
    return OllamaProvider(settings.ollama_host)


def make_llm(
    settings: Settings,
    config_dir: Path,
    *,
    run_id: str | None = None,
    recorder: Callable[[CallRecord], None] | None = None,
    provider: Provider | None = None,
) -> LLM:
    return LLM(
        provider or make_provider(settings),
        load_models_cfg(config_dir),
        settings,
        run_id=run_id,
        recorder=recorder,
    )
