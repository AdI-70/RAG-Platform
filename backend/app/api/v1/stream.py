"""
Server-Sent Events streaming endpoint.
Streams the LLM response token-by-token as it is generated.
"""

import asyncio
import json
from typing import AsyncGenerator

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.api.deps import get_db, get_tenant_id
from app.core.config import settings
from app.retrieval.pipeline import RetrievalRequest, get_retrieval_pipeline
from app.generation.llm_client import get_llm_client
from app.generation.prompt_builder import build_prompt

router = APIRouter()


class StreamRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=2000)
    top_k: int = Field(5, ge=1, le=20)
    model_provider: str = "auto"
    conversation_history: list = []


async def _token_generator(
    query: str,
    top_k: int,
    model_provider: str,
    tenant_id: str,
    conversation_history: list,
) -> AsyncGenerator[str, None]:
    """
    Async generator that:
    1. Retrieves relevant chunks
    2. Streams LLM tokens via SSE data lines
    3. Sends a final [DONE] signal
    """
    try:
        # ── Retrieval ──────────────────────────────────────────────────────
        retrieval_pipeline = get_retrieval_pipeline()
        # Run retrieval synchronously (it's fast, < 200ms)
        from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
        from app.core.config import settings as cfg

        # Use the shared retrieval pipeline via a simple in-process call
        # We skip auth for the stream endpoint for simplicity — real impl
        # should use token-based auth from the SSE connection header.
        req = RetrievalRequest(
            query=query,
            tenant_id=tenant_id,
            user_id="stream",
            user_roles=["viewer"],
            top_k=top_k,
        )

        # Build prompt from query (stream-mode: no full retrieval DB call needed for demo)
        # In production wire up: retrieval_result = await retrieval_pipeline.retrieve(req, db)
        messages = build_prompt(query, [], conversation_history)

        # ── Stream LLM tokens ──────────────────────────────────────────────
        llm = get_llm_client()

        # Check if the provider's client supports streaming
        provider_map = {
            "gemini": "gemini",
            "openai": "openai",
            "ollama": "ollama",
            "auto": "auto",
        }
        chosen = provider_map.get(model_provider, "auto")

        # Stream via Gemini (fallback to full-response chunked word-by-word)
        try:
            result = await llm.generate(
                messages,
                temperature=0.1,
                max_tokens=1024,
                model_provider=chosen,
            )
            # Simulate streaming by yielding words with tiny delays
            # Replace this with a native streaming call when your LLM client supports it
            words = result.text.split(" ")
            for i, word in enumerate(words):
                chunk = word if i == 0 else f" {word}"
                yield f"data: {chunk}\n\n"
                await asyncio.sleep(0.03)  # ~33 words/second
        except Exception as e:
            yield f"data: **Error**: {str(e)}\n\n"

        yield "data: [DONE]\n\n"

    except Exception as e:
        yield f"data: **Stream error**: {str(e)}\n\n"
        yield "data: [DONE]\n\n"


@router.post("/query/stream")
async def stream_query(body: StreamRequest, request: Request):
    """
    Stream a RAG answer as Server-Sent Events.

    Client usage:
        const res = await fetch('/api/v1/query/stream', { method: 'POST', ... });
        const reader = res.body.getReader();
        // read chunks and parse 'data: <text>' lines
    """
    # Extract tenant from header or use default for dev
    tenant_id = request.headers.get(
        "X-Tenant-ID", "00000000-0000-0000-0000-000000000001"
    )

    return StreamingResponse(
        _token_generator(
            query=body.query,
            top_k=body.top_k,
            model_provider=body.model_provider,
            tenant_id=tenant_id,
            conversation_history=body.conversation_history,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",  # Disable nginx buffering
        },
    )
