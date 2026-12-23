"""Minimal JSON-mode clients for the two approved providers."""

from __future__ import annotations

from typing import Protocol

import httpx


class LLMError(Exception):
    pass


class LLM(Protocol):
    name: str

    def complete(self, system: str, messages: list[dict]) -> str: ...


class OpenAIClient:
    def __init__(self, api_key: str, model: str, timeout: float = 45, transport: httpx.BaseTransport | None = None):
        self.name, self._model = f"openai:{model}", model
        self._http = httpx.Client(
            base_url="https://api.openai.com/v1", timeout=timeout, transport=transport,
            headers={"Authorization": f"Bearer {api_key}"},
        )

    def complete(self, system: str, messages: list[dict]) -> str:
        body = _post(self._http, "/chat/completions", {
            "model": self._model,
            "messages": [{"role": "system", "content": system}, *messages],
            "response_format": {"type": "json_object"},
        })
        return _dig(body, "choices", 0, "message", "content")


class GeminiClient:
    def __init__(self, api_key: str, model: str, timeout: float = 45, transport: httpx.BaseTransport | None = None):
        self.name, self._model = f"gemini:{model}", model
        self._http = httpx.Client(
            base_url="https://generativelanguage.googleapis.com/v1beta", timeout=timeout, transport=transport,
            headers={"x-goog-api-key": api_key},
        )

    def complete(self, system: str, messages: list[dict]) -> str:
        roles = {"user": "user", "assistant": "model"}
        body = _post(self._http, f"/models/{self._model}:generateContent", {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": roles[m["role"]], "parts": [{"text": m["content"]}]} for m in messages],
            "generationConfig": {"responseMimeType": "application/json"},
        })
        return _dig(body, "candidates", 0, "content", "parts", 0, "text")


def _post(http: httpx.Client, path: str, payload: dict) -> dict:
    try:
        response = http.post(path, json=payload)
        response.raise_for_status()
        return response.json()
    except httpx.HTTPStatusError as exc:
        raise LLMError(f"provider returned HTTP {exc.response.status_code}") from exc
    except (httpx.HTTPError, ValueError) as exc:
        raise LLMError(f"provider request failed: {type(exc).__name__}") from exc


def _dig(body, *path) -> str:
    try:
        for key in path:
            body = body[key]
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMError("provider returned no text") from exc
    if not isinstance(body, str):
        raise LLMError("provider returned no text")
    return body


def make_llm(provider: str, api_key: str, model: str) -> LLM | None:
    if not provider:
        return None
    clients = {"openai": OpenAIClient, "gemini": GeminiClient}
    if provider not in clients:
        raise ValueError(f"LLM_PROVIDER must be one of {sorted(clients)}")
    if not api_key or not model:
        raise ValueError("LLM_API_KEY and LLM_MODEL are required when LLM_PROVIDER is set")
    return clients[provider](api_key, model)
