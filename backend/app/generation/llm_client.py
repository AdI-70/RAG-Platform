"""
Provider-agnostic LLM client supporting Gemini (primary) and OpenAI (fallback).
Handles streaming, token counting, cost estimation, and automatic failover.
"""

import asyncio
import re
from dataclasses import dataclass
from typing import AsyncIterator, List, Optional

from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
)

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

# Token pricing (USD per 1M tokens — approximate as of 2024)
PRICING = {
    "gemini-1.5-flash": {"input": 0.075, "output": 0.30},
    "gemini-1.5-pro": {"input": 3.50, "output": 10.50},
    "gpt-4o-mini": {"input": 0.15, "output": 0.60},
    "gpt-4o": {"input": 5.00, "output": 15.00},
}


@dataclass
class GenerationResult:
    text: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    provider: str
    finish_reason: str = "stop"


class GeminiClient:
    """Async Gemini generation client."""

    def __init__(self, model: str = None):
        self.model = model or settings.gemini_gen_model
        self._genai = None

    def _get_genai(self):
        if self._genai is None:
            import google.generativeai as genai

            genai.configure(api_key=settings.gemini_api_key)
            self._genai = genai
        return self._genai

    @retry(
        retry=retry_if_exception_type(Exception),
        stop=stop_after_attempt(2),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        reraise=True,
    )
    async def generate(
        self,
        messages: List[dict],
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> GenerationResult:
        """Generate a response using Gemini API."""
        genai = self._get_genai()
        loop = asyncio.get_event_loop()

        def _sync_generate():
            model = genai.GenerativeModel(
                self.model,
                system_instruction=next(
                    (m["content"] for m in messages if m["role"] == "system"), None
                ),
                generation_config={
                    "temperature": temperature,
                    "max_output_tokens": max_tokens,
                    "candidate_count": 1,
                },
            )
            # Convert messages to Gemini format (skip system — handled above)
            history = []
            chat_messages = [m for m in messages if m["role"] != "system"]
            for msg in chat_messages[:-1]:
                role = "user" if msg["role"] == "user" else "model"
                history.append({"role": role, "parts": [msg["content"]]})

            last_user = chat_messages[-1]["content"]
            chat = model.start_chat(history=history)
            response = chat.send_message(last_user)
            return response

        response = await loop.run_in_executor(None, _sync_generate)
        text = response.text or ""

        # Count tokens (Gemini provides usage metadata)
        prompt_tokens = 0
        completion_tokens = 0
        try:
            usage = response.usage_metadata
            prompt_tokens = usage.prompt_token_count
            completion_tokens = usage.candidates_token_count
        except Exception:
            # Estimate if not available
            prompt_tokens = sum(len(m["content"].split()) * 4 // 3 for m in messages)
            completion_tokens = len(text.split()) * 4 // 3

        cost_usd = _calculate_cost(self.model, prompt_tokens, completion_tokens)

        return GenerationResult(
            text=text,
            model=self.model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost_usd=cost_usd,
            provider="gemini",
        )

    async def generate_stream(
        self,
        messages: List[dict],
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> AsyncIterator[str]:
        """Stream generation tokens."""
        genai = self._get_genai()
        loop = asyncio.get_event_loop()

        def _sync_stream():
            model = genai.GenerativeModel(
                self.model,
                system_instruction=next(
                    (m["content"] for m in messages if m["role"] == "system"), None
                ),
                generation_config={
                    "temperature": temperature,
                    "max_output_tokens": max_tokens,
                },
            )
            chat_messages = [m for m in messages if m["role"] != "system"]
            last_user = chat_messages[-1]["content"]
            return model.generate_content(last_user, stream=True)

        stream = await loop.run_in_executor(None, _sync_stream)
        for chunk in stream:
            if chunk.text:
                yield chunk.text


class OpenAIClient:
    """Async OpenAI generation client (fallback)."""

    def __init__(self, model: str = None):
        self.model = model or settings.openai_gen_model
        self._client = None

    def _get_client(self):
        if self._client is None:
            from openai import AsyncOpenAI

            self._client = AsyncOpenAI(api_key=settings.openai_api_key)
        return self._client

    @retry(
        retry=retry_if_exception_type(Exception),
        stop=stop_after_attempt(2),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        reraise=True,
    )
    async def generate(
        self,
        messages: List[dict],
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> GenerationResult:
        client = self._get_client()
        response = await client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        text = response.choices[0].message.content or ""
        prompt_tokens = response.usage.prompt_tokens
        completion_tokens = response.usage.completion_tokens
        cost_usd = _calculate_cost(self.model, prompt_tokens, completion_tokens)

        return GenerationResult(
            text=text,
            model=self.model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost_usd=cost_usd,
            provider="openai",
            finish_reason=response.choices[0].finish_reason,
        )

    async def generate_stream(
        self,
        messages: List[dict],
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> AsyncIterator[str]:
        client = self._get_client()
        stream = await client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=True,
        )
        async for chunk in stream:
            delta = chunk.choices[0].delta.content
            if delta:
                yield delta


class OllamaClient:
    """Async Ollama generation client (local model)."""

    def __init__(self, model: str = None):
        self.model = model or settings.ollama_gen_model
        self._client = None

    def _get_client(self):
        if self._client is None:
            from openai import AsyncOpenAI

            self._client = AsyncOpenAI(
                api_key="ollama",  # Not required for ollama, but OpenAI client needs something
                base_url=f"{settings.ollama_base_url}/v1",
            )
        return self._client

    @retry(
        retry=retry_if_exception_type(Exception),
        stop=stop_after_attempt(2),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        reraise=True,
    )
    async def generate(
        self,
        messages: List[dict],
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> GenerationResult:
        client = self._get_client()
        response = await client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        text = response.choices[0].message.content or ""

        # Ollama usage metrics can sometimes be absent or named differently
        prompt_tokens = (
            response.usage.prompt_tokens
            if hasattr(response, "usage") and response.usage
            else 0
        )
        completion_tokens = (
            response.usage.completion_tokens
            if hasattr(response, "usage") and response.usage
            else 0
        )
        cost_usd = 0.0  # Free for local

        return GenerationResult(
            text=text,
            model=self.model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost_usd=cost_usd,
            provider="ollama",
            finish_reason=response.choices[0].finish_reason
            if hasattr(response.choices[0], "finish_reason")
            else "stop",
        )

    async def generate_stream(
        self,
        messages: List[dict],
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> AsyncIterator[str]:
        client = self._get_client()
        stream = await client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=True,
        )
        async for chunk in stream:
            delta = chunk.choices[0].delta.content
            if delta:
                yield delta


class LLMClient:
    """
    Provider-agnostic LLM client.
    Tries primary provider first, falls back to secondary on failure.
    Escalates to Pro model for complex (multi-hop) queries.
    """

    def __init__(self):
        self._gemini_flash = GeminiClient(settings.gemini_gen_model)
        self._gemini_pro = GeminiClient(settings.gemini_pro_model)
        self._openai = OpenAIClient(settings.openai_gen_model)
        self._ollama = OllamaClient(settings.ollama_gen_model)

    def _get_primary(self, use_pro: bool = False):
        if settings.llm_primary_provider == "gemini":
            return self._gemini_pro if use_pro else self._gemini_flash
        if settings.llm_primary_provider == "ollama":
            return self._ollama
        return self._openai

    def _get_fallback(self, use_pro: bool = False):
        if settings.llm_fallback_provider == "openai":
            return self._openai
        if settings.llm_fallback_provider == "ollama":
            return self._ollama
        return self._gemini_flash

    async def generate(
        self,
        messages: List[dict],
        temperature: float = 0.1,
        max_tokens: int = 1024,
        use_pro: bool = False,
        model_provider: str = "auto",
    ) -> GenerationResult:
        """Generate with automatic fallback and dynamic routing."""
        if model_provider == "ollama":
            primary = self._ollama
        elif model_provider == "gemini":
            primary = self._gemini_pro if use_pro else self._gemini_flash
        elif model_provider == "openai":
            primary = self._openai
        else:
            primary = self._get_primary(use_pro)
        try:
            result = await primary.generate(messages, temperature, max_tokens)
            logger.info(
                "Generation complete",
                model=result.model,
                provider=result.provider,
                prompt_tokens=result.prompt_tokens,
                completion_tokens=result.completion_tokens,
                cost_usd=f"{result.cost_usd:.6f}",
            )
            return result
        except Exception as e:
            logger.warning(
                "Primary LLM failed, trying fallback",
                provider=settings.llm_primary_provider,
                error=str(e),
            )
            fallback = self._get_fallback(use_pro)
            result = await fallback.generate(messages, temperature, max_tokens)
            logger.info(
                "Fallback generation complete",
                model=result.model,
                provider=result.provider,
            )
            return result


def _calculate_cost(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    """Calculate USD cost for a generation request."""
    pricing = PRICING.get(model, {"input": 0.15, "output": 0.60})
    return (prompt_tokens * pricing["input"] / 1_000_000) + (
        completion_tokens * pricing["output"] / 1_000_000
    )


# Module-level singleton
_llm_client: Optional[LLMClient] = None


def get_llm_client() -> LLMClient:
    global _llm_client
    if _llm_client is None:
        _llm_client = LLMClient()
    return _llm_client
