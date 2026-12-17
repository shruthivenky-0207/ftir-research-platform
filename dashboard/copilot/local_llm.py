"""Optional local language model through an ALREADY-RUNNING Ollama server on this computer.

- Loopback only (127.0.0.1). Any other host is refused.
- Never pulls or downloads a model; uses only models already installed.
- Short timeouts; on any failure the copilot falls back to the deterministic assistant.
Status on this Mac (checked 2026-11-10): Ollama is NOT installed, so this adapter reports unavailable.
"""

from __future__ import annotations

import json
import urllib.request
from dataclasses import dataclass

HOST = "http://127.0.0.1:11434"
PREFERRED = (
    "llama3.2:3b",
    "qwen2.5:3b",
    "phi3:mini",
    "gemma2:2b",
    "llama3.2",
    "qwen2.5:7b",
    "llama3.1:8b",
    "mistral:7b",
)
MAX_MODEL_BYTES = 6 * 1024**3  # 16 GB RAM machine: keep weights below ~6 GB


@dataclass
class LocalLLM:
    host: str = HOST
    model: str | None = None
    timeout: float = 30.0

    def __post_init__(self):
        if not (
            self.host.startswith("http://127.0.0.1:") or self.host.startswith("http://localhost:")
        ):
            raise ValueError("local_llm only talks to a loopback address")

    def _get(self, path: str, timeout: float):
        with urllib.request.urlopen(self.host + path, timeout=timeout) as r:  # noqa: S310 (loopback, fixed scheme)
            return json.loads(r.read())

    def installed(self) -> list[dict]:
        try:
            return self._get("/api/tags", 0.4).get("models", [])
        except Exception:
            return []

    def select(self) -> str | None:
        models = [m for m in self.installed() if int(m.get("size", 0)) <= MAX_MODEL_BYTES]
        names = [m.get("name", "") for m in models]
        for p in PREFERRED:
            for n in names:
                if n == p or n.startswith(p + ":") or (":" not in p and n.split(":")[0] == p):
                    self.model = n
                    return n
        self.model = names[0] if names else None
        return self.model

    def available(self) -> bool:
        return bool(self.model or self.select())

    def chat(self, messages: list[dict]) -> str | None:
        if not self.available():
            return None
        body = json.dumps({"model": self.model, "messages": messages, "stream": False,
                           "options": {"temperature": 0, "num_predict": 320}}).encode()  # fmt: skip
        headers = {"Content-Type": "application/json"}
        req = urllib.request.Request(self.host + "/api/chat", data=body, headers=headers)  # noqa: S310
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:  # noqa: S310
                return json.loads(r.read()).get("message", {}).get("content")
        except Exception:
            return None
