import json
from app.generation.prompt_builder import build_rag_prompt
from app.generation.llm_client import LLMClient


class AnswerComposerAgent:
    """
    Agent 3: Answer Composer.
    Uses the retrieved evidence and query to compose a strictly grounded answer.
    """

    def __init__(self, llm_client: LLMClient):
        self.llm = llm_client

    async def compose(
        self, query: str, retrieved_chunks: list, use_pro: bool = False
    ) -> dict:
        prompt = build_rag_prompt(query, retrieved_chunks)
        response_text = await self.llm.generate(
            prompt, temperature=0.0, use_pro_model=use_pro
        )

        try:
            # The prompt builder forces JSON format
            return json.loads(response_text)
        except json.JSONDecodeError:
            # Fallback if the model failed to return strict JSON
            return {
                "answer": response_text,
                "citations": [],
                "confidence": "low",
                "refusal_reason": "Failed to parse model output as JSON.",
                "used_chunks": [],
            }
