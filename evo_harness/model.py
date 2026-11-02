from __future__ import annotations

import os
import copy
from pathlib import Path
from typing import Any

import httpx

from .config import ModelRoute


def load_dotenv(path: str | Path = ".env") -> None:
    """Load KEY=value pairs without overriding existing process variables."""

    env_path = Path(path)
    if not env_path.exists():
        return

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue

        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


class OpenAICompatibleModel:
    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout: float = 120.0,
        temperature: float = 0.2,
):
        load_dotenv()
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY", "")
        self.base_url = (
            base_url
            or os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")
        ).rstrip("/")
        self.model = model or os.environ.get("EVO_MODEL", "gpt-4.1-mini")
        self.timeout = timeout
        self.temperature = temperature
        self.last_usage: dict[str, int] | None = None

    def with_route(self, route: ModelRoute) -> "OpenAICompatibleModel":
        """Return an independently configured client for one model role."""

        configured = copy.copy(self)
        configured.model = route.model
        configured.temperature = route.temperature
        configured.max_completion_tokens = route.max_completion_tokens
        configured.last_usage = None
        return configured

    async def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
    ) -> dict[str, Any]:
        if not self.api_key:
            raise RuntimeError("OPENAI_API_KEY 未设置")

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
        }

        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        if getattr(self, "max_completion_tokens", None) is not None:
            payload["max_tokens"] = int(self.max_completion_tokens)

        self.last_usage = None
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(
                f"{self.base_url}/chat/completions",
                headers=headers,
                json=payload,
            )

        if resp.status_code >= 400:
            raise RuntimeError(f"模型请求失败 {resp.status_code}: {resp.text}")

        data = resp.json()

        try:
            usage = data.get("usage")
            if isinstance(usage, dict):
                self.last_usage = {
                    key: int(usage.get(key, 0))
                    for key in (
                        "prompt_tokens",
                        "completion_tokens",
                        "total_tokens",
                    )
                }
            return data["choices"][0]["message"]
        except Exception as exc:
            raise RuntimeError(f"模型响应格式异常: {data}") from exc
