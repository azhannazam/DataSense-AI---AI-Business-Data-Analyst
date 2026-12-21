"""Minimal Ollama HTTP client. The only outbound network dependency of the application.

Replies are streamed, so cancelling the calling task closes the connection and Ollama stops generating.
"""

import asyncio
import json
import time
import weakref
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from app.config import get_config
from app.errors import AppError

SEED = 42
CONTEXT_TOKENS = 8192  # one fixed size, so the model is not reloaded between calls


@dataclass
class Reply:
    text: str
    ms: int


class LLM(Protocol):
    async def chat(self, model: str, messages: list[dict[str, str]], schema: dict[str, Any] | None = None,
                   max_tokens: int = 1000) -> Reply: ...


def _matches(installed: str, wanted: str) -> bool:
    return installed == wanted or installed == f"{wanted}:latest"


def model_present(model: str) -> bool:
    cfg = get_config()
    if cfg.llm_mode == "scripted":
        return True
    reply = httpx.get(f"{cfg.ollama_url}/api/tags", timeout=3, trust_env=False)
    reply.raise_for_status()
    return any(_matches(m["name"], model) for m in reply.json().get("models", []))


class OllamaLLM:
    """At most `llm_max_concurrency` generations run at once; others wait their turn."""

    def __init__(self) -> None:
        self._slots: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = weakref.WeakKeyDictionary()

    def _slot(self) -> asyncio.Semaphore:
        return self._slots.setdefault(asyncio.get_running_loop(), asyncio.Semaphore(get_config().llm_max_concurrency))

    async def chat(self, model: str, messages: list[dict[str, str]], schema: dict[str, Any] | None = None,
                   max_tokens: int = 1000) -> Reply:
        cfg = get_config()
        body: dict[str, Any] = {
            "model": model, "messages": messages, "stream": True, "keep_alive": "15m",
            "options": {"temperature": 0, "seed": SEED, "num_ctx": CONTEXT_TOKENS, "num_predict": max_tokens},
        }
        if schema:
            body["format"] = schema
        async with self._slot():
            started = time.perf_counter()
            try:
                async with asyncio.timeout(cfg.llm_timeout_seconds):
                    text = await self._stream(f"{cfg.ollama_url}/api/chat", body)
            except TimeoutError as exc:
                raise AppError("LLM_UNAVAILABLE", "The model took too long to answer. Try a shorter question, or try again.") from exc
            return Reply(text, round((time.perf_counter() - started) * 1000))

    async def _stream(self, url: str, body: dict[str, Any]) -> str:
        for attempt in range(3):
            try:
                return await self._once(url, body)
            except httpx.ConnectError:
                if attempt < 2:
                    await asyncio.sleep(0.3 * (attempt + 1))
            except httpx.HTTPError as exc:
                raise AppError("LLM_UNAVAILABLE", "The connection to Ollama was lost. Try again.") from exc
        raise AppError("LLM_UNAVAILABLE", "Ollama is not running. Start it, then ask again. "
                                          "Your data, history and dashboard still work.")

    async def _once(self, url: str, body: dict[str, Any]) -> str:
        parts: list[str] = []
        async with (httpx.AsyncClient(timeout=httpx.Timeout(None, connect=3), trust_env=False) as client,
                    client.stream("POST", url, json=body) as reply):
            if reply.status_code == 404:
                raise AppError("MODEL_NOT_FOUND", f"The model {body['model']} is not installed. Run: ollama pull {body['model']}")
            if reply.status_code != 200:
                raise AppError("LLM_UNAVAILABLE", f"Ollama answered with an error ({reply.status_code}).")
            async for line in reply.aiter_lines():
                if not line:
                    continue
                part = json.loads(line)
                if part.get("error"):
                    raise AppError("LLM_UNAVAILABLE", "Ollama stopped with an error. It may be short of memory.")
                parts.append(part.get("message", {}).get("content", ""))
        return "".join(parts)


_ollama = OllamaLLM()


def get_llm() -> LLM:
    """The real client, or in LLM_MODE=scripted the test double from the test suite (not shipped in the image)."""
    if get_config().llm_mode == "scripted":
        from tests.fakes import fake_llm  # noqa: PLC0415

        return fake_llm.current
    return _ollama
