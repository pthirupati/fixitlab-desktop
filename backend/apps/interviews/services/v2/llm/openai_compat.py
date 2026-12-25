"""Generic OpenAI-compatible ``/chat/completions`` adapter for FREE, self-hosted open-weights servers.

Presets (both free, no data leaves your infrastructure when the URL is local):
  * ``ollama``        default http://127.0.0.1:11434/v1, model qwen2.5:3b-instruct, no key needed
  * ``openai_compat`` any ``INTERVIEW_LLM_BASE_URL`` (llama.cpp ``llama-server``, vLLM, ...); key optional

Candidate text is sent to whatever endpoint you configure.  Keep it on localhost / your own server.
"""

from __future__ import annotations

from .base import LLMConfig, LLMError, LLMProvider, post_json


class OpenAICompatProvider(LLMProvider):
    name = "openai_compat"
    max_tokens, temperature, json_mode = 120, 0.6, False  # a caller that needs more sets them on its instance

    def __init__(self, config: LLMConfig):
        if not config.base_url:
            raise LLMError("openai_compat: INTERVIEW_LLM_BASE_URL is required (self-hosted server URL)")
        if not config.model:
            raise LLMError("openai_compat: INTERVIEW_LLM_MODEL is required")
        self._cfg = config

    def complete(self, system: str, user: str, timeout: float) -> str:
        base = self._cfg.base_url.rstrip("/")
        headers = {"Authorization": f"Bearer {self._cfg.api_key}"} if self._cfg.api_key else {}
        body = {"model": self._cfg.model, "max_tokens": self.max_tokens, "temperature": self.temperature, "stream": False,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if self.json_mode:
            body["response_format"] = {"type": "json_object"}
        data = post_json(base + "/chat/completions", headers, body, timeout, self.name)
        try:
            text = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise LLMError("openai_compat: unexpected response shape") from None
        if not isinstance(text, str) or not text.strip():
            raise LLMError("openai_compat: empty response")
        return text
