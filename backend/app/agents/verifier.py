from app.generation.citations import verify_citations

class CitationVerifierAgent:
    """
    Agent 4: Citation Verifier.
    Enforces that every citation made by the Composer actually exists in the retrieved context.
    """
    
    def verify(self, parsed_response: dict, retrieved_chunks: list) -> dict:
        """
        Returns a dictionary with validation flags.
        """
        if parsed_response.get("refusal_reason"):
            # It's a refusal, inherently "safe" from a hallucination perspective
            return {
                "is_grounded": True,
                "is_insufficient": True,
                "citations": []
            }
            
        citations = parsed_response.get("citations", [])
        verified_citations, is_grounded = verify_citations(citations, retrieved_chunks)
        
        return {
            "is_grounded": is_grounded,
            "is_insufficient": not is_grounded,
            "citations": verified_citations
        }
