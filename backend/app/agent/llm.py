"""Chat model behind a small interface, so the model or runtime can be swapped."""

import json
from typing import Protocol

import httpx


class LLMError(Exception):
    pass


class LLM(Protocol):
    model: str

    def complete_json(self, system: str, user: str, schema: dict) -> dict: ...


class OllamaLLM:
    def __init__(self, url: str, model: str, client: httpx.Client | None = None) -> None:
        self.url = url.rstrip("/")
        self.model = model
        # Local models on a small machine can take minutes for long notes.
        self.client = client or httpx.Client(timeout=600)

    def complete_json(self, system: str, user: str, schema: dict) -> dict:
        try:
            response = self.client.post(
                f"{self.url}/api/chat",
                json={
                    "model": self.model,
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                    # Constrains the output to this JSON schema.
                    "format": schema,
                    "stream": False,
                    "think": False,
                    "options": {"temperature": 0},
                },
            )
            response.raise_for_status()
            content = response.json()["message"]["content"]
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise LLMError(f"chat request to {self.url} failed: {exc}") from exc
        try:
            return json.loads(content)
        except ValueError as exc:
            raise LLMError("model did not return valid JSON") from exc
